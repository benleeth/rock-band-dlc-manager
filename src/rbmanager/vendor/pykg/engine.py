import hashlib
import os
import re
import struct
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from Cryptodome.Cipher import AES
from Cryptodome.Util import Counter
from rbmanager.crypto import get_backend

CONTENT_ID_RE = re.compile(r'^[A-Z0-9]{6}-[A-Z0-9]{9}_[0-9]{2}-[A-Z0-9_]{16}$')
CRYPT_CHUNK = 256 * 1024
FLAG_DIR = 0x04
HDR_FMT = '>4sHHIIIIQQQ48s16s16s'
HDR_SIZE = struct.calcsize(HDR_FMT)
ITEM_FMT = '>IIQQII'
ITEM_RECORD_SIZE = 0x20
PKG_DIGEST_BLOCK = 0x40
PKG_FOOTER_SIZE = 0x60
PKG_MAGIC = b'\x7fPKG'
PKG_RELEASE_TYPE_DEBUG = 0x0000
PKG_TYPE_PS3 = 0x0001
PS3_NPDRM_KEY = bytes.fromhex('2e7b71d7c9c9a14ea3221f188828b8f8')
SAFE_FOLDER_RE = re.compile(r'[A-Za-z0-9_-]{1,32}')
TYPE_NPDRM_SELF = 0x01
TYPE_OVERWRITE = 0x80000000
TYPE_RAW = 0x03

@dataclass
class PkgSettings:
    content_id: str
    content_type: int = 5
    package_flags: int = 0xE
    drm_type: int = 3
    package_revision: int = 0x1061
    package_version: int = 0
    eboot_is_npdrm_self: bool = False

def align16(n: int) -> int:
    return (n + 15) & ~15

def read_header(f) -> dict:
    f.seek(0)
    raw = f.read(HDR_SIZE)
    if len(raw) < HDR_SIZE:
        raise ValueError("File too small to be a PKG")

    (magic, revision, pkg_type, meta_offset, meta_count, metadata_size, item_count,
     total_size, data_offset, data_size, content_id_raw, digest, riv) = struct.unpack(HDR_FMT, raw)

    if magic != PKG_MAGIC:
        raise ValueError(f"Not a valid PKG file (magic={magic!r})")

    if pkg_type != PKG_TYPE_PS3:
        raise ValueError(f"Not a PS3 PKG (type={pkg_type:#06x}). "
                         "Only PS3 NPDRM PKGs are supported.")

    content_id = content_id_raw.rstrip(b"\x00").decode('ascii', errors='replace')
    return {
        'item_count': item_count,
        'data_offset': data_offset,
        'content_id': content_id,
        'iv': riv,
        'qa_digest': digest,
        'release_type': revision,
        'meta_offset': meta_offset,
        'meta_count': meta_count,
        'metadata_size': metadata_size,
        'total_size': total_size,
        'data_size': data_size,
        'package_type': pkg_type,
    }

def decrypt_region(f, hdr, stream_pos, size):
    if size == 0:
        return b''
    block_start = stream_pos & ~0xF
    prefix_len = stream_pos - block_start
    f.seek(hdr['data_offset'] + block_start)
    enc = f.read((prefix_len + size + 15) & ~0xF)
    got = len(enc)
    plain = crypt_stream(hdr, enc + bytes(-got % 16), block_start)
    return plain[prefix_len:min(prefix_len + size, got)]

def parse_sfo(data: bytes) -> dict | None:
    if data[:4] != b'\0PSF':
        return None

    key_table_start = struct.unpack_from('<I', data, 0x08)[0]
    data_table_start = struct.unpack_from('<I', data, 0x0C)[0]
    entry_count = struct.unpack_from('<I', data, 0x10)[0]

    result = {}

    for i in range(entry_count):
        entry_off = 0x14 + i * 0x10

        key_off, fmt, size, max_size, data_off = struct.unpack_from(
            '<HHIII', data, entry_off
        )

        key_start = key_table_start + key_off
        key_end = data.find(b'\0', key_start)
        if key_end == -1:
            continue

        key = data[key_start:key_end].decode('utf-8', errors='ignore')

        val_start = data_table_start + data_off
        raw = data[val_start:val_start + size]
        value = raw.rstrip(b'\0').decode('utf-8', errors='ignore')

        if key == 'TITLE_ID':
            result['TITLE_ID'] = value
        elif key == 'APP_VER':
            result['APP_VER'] = value
        elif key == 'TITLE':
            result['TITLE'] = value

    return result if 'TITLE_ID' in result else None

def parse_version(v: str) -> tuple:
    parts = v.strip().split('.')
    cleaned = []

    for p in parts:
        try:
            cleaned.append(int(p))
        except ValueError:
            cleaned.append(0)

    while len(cleaned) < 2:
        cleaned.append(0)

    return tuple(cleaned)

def find_title_id_and_version(f, items, hdr, log):
    for name, d_off, d_size, _ in items:
        if d_size == 0 or not name.upper().endswith('PARAM.SFO'):
            continue

        info = parse_sfo(decrypt_region(f, hdr, d_off, d_size))
        if info:
            tid, ver, title = info.get('TITLE_ID'), info.get('APP_VER'), info.get('TITLE', '')

            log(f"TITLE: {title}\n")
            log(f"TITLE_ID: {tid}\n")
            log(f"APP_VER: {ver}\n")

            return tid, ver, title
    log("ERROR: PARAM.SFO DOES NOT CONTAIN ONE OF THE FOLLOWING: TITLE_ID or APP_VER")
    return None, None, None

def verify_pkg_hash(pkg_path: Path, log_cb=None) -> tuple[bool, str]:
    try:
        file_size = pkg_path.stat().st_size
    except OSError as e:
        return False, f"Could not get file attributes: {e}"

    if file_size < 32:
        return False, "File too small to contain a PackageDigest"

    body_size = file_size - 32
    h = hashlib.sha1(usedforsecurity=False)
    try:
        with open(pkg_path, 'rb') as f:
            remaining = body_size
            while remaining > 0:
                chunk = f.read(min(CRYPT_CHUNK, remaining))
                if not chunk:
                    break
                h.update(chunk)
                remaining -= len(chunk)
            stored_hash = f.read(20)
    except OSError as e:
        return False, f"Could not read file: {e}"

    if stored_hash == bytes(20):
        return True, "No PackageDigest (homebrew PKG)"

    computed_hash = h.digest()
    if computed_hash == stored_hash:
        return True, f"SHA-1 Hash: {computed_hash.hex()}"
    else:
        return False, (f"Hash MISMATCH!\n"
                       f"stored: {stored_hash.hex()}\n"
                       f"computed: {computed_hash.hex()}")

def title_id_from_content_id(content_id: str) -> str | None:
    m = re.match(r'^[A-Z0-9]{6}-([A-Z0-9]{9})_', content_id)
    return m.group(1) if m else None

def read_install_folder(f, hdr: dict) -> str | None:
    f.seek(hdr['meta_offset'])
    for _ in range(hdr['meta_count']):
        head = f.read(8)
        if len(head) < 8:
            break
        pid, psz = struct.unpack('>II', head)
        data = f.read(psz)
        if pid == 0x0A and psz > 8:
            return data[8:].rstrip(b'\0').decode('ascii', 'replace') or None
    return None

def resolve_folder_name(f, hdr: dict, sfo_title_id: str | None) -> str | None:
    for candidate in (read_install_folder(f, hdr),
                      title_id_from_content_id(hdr['content_id']),
                      sfo_title_id):
        if candidate and SAFE_FOLDER_RE.fullmatch(candidate):
            return candidate
    return None

def read_items(f, hdr):
    table = decrypt_region(f, hdr, 0, hdr['item_count'] * ITEM_RECORD_SIZE)
    items = []
    for i in range(hdr['item_count']):
        n_off, n_size, d_off, d_size, flags, _ = struct.unpack_from(ITEM_FMT, table, i * ITEM_RECORD_SIZE)
        name = decrypt_region(f, hdr, n_off, n_size).rstrip(b'\0').decode('utf-8', 'replace') if n_size else ''
        items.append((name, d_off, d_size, flags))
    return items

def extract_pkg(pkg_path: Path, dest_root: Path, progress_cb=None, log_cb=None) -> str:
    def log(msg: str):
        if log_cb:
            log_cb(msg)

    with open(pkg_path, 'rb') as f:
        hdr = read_header(f)
        item_count = hdr['item_count']
        content_id = hdr['content_id']

        log(f"CONTENT-ID: {content_id}\n")
        log(f"ITEMS: {item_count}\n")

        items = read_items(f, hdr)
        sfo_title_id, _, _ = find_title_id_and_version(f, items, hdr, log)
        title_id = resolve_folder_name(f, hdr, sfo_title_id)
        if is_path_pkg([name for name, *_ in items]):
            raise ValueError("Path-traversal packages are not supported.")

        if not title_id:
            raise ValueError("Could not determine a folder name: bad Content ID and no TITLE_ID in PARAM.SFO.\n"
                            "If this is a DLC PKG, the install-folder metadata was not found.")

        for index, (name, item_data_off, item_data_size, flags) in enumerate(items):
            if not name:
                if progress_cb:
                    progress_cb(index + 1, item_count)
                continue
            if name in ('.', '..'):
                continue

            is_dir = bool(flags & FLAG_DIR)

            safe_extract_path(dest_root, name)

            dest = safe_extract_path(
                dest_root,
                f"{title_id}/{name}",
            )

            if is_dir:
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with open(dest, "xb") as out:
                    while written < item_data_size:
                        chunk_size = min(CRYPT_CHUNK, item_data_size - written)
                        data = decrypt_region(f, hdr, item_data_off + written, chunk_size)
                        if not data:
                            raise IOError("Unexpected EOF while decrypting")
                        out.write(data)
                        written += len(data)
                size_kb = item_data_size / 1024
                log(f"EXTRACTING FILE:  {name}  ({size_kb:,.1f} KB)\n")

            if progress_cb:
                progress_cb(index + 1, item_count)

    return title_id

def safe_extract_path(root: Path, name: str) -> Path:
    if not name or '\x00' in name:
        raise ValueError(f"Invalid package path: {name!r}")

    normalized = name.replace('\\', '/')
    posix_path = PurePosixPath(normalized)
    windows_path = PureWindowsPath(normalized)

    if (
        posix_path.is_absolute()
        or windows_path.drive
        or windows_path.root
        or '..' in posix_path.parts
        or not posix_path.parts
    ):
        raise ValueError(f"Unsafe package path: {name!r}")

    root = root.resolve()
    destination = root

    for part in posix_path.parts:
        destination = destination / part

        if destination.is_symlink():
            raise ValueError(
                f"Symbolic link in extraction path: {destination}"
            )

    if not destination.resolve().is_relative_to(root):
        raise ValueError(f"Path escapes extraction root: {name!r}")

    return destination

def debug_keystream(
    key16: bytes,
    first_block: int,
    nbytes: int,
) -> bytes:
    return get_backend().debug_keystream(
        key16,
        first_block,
        nbytes,
    )

def get_debug_keystream_block(key16: bytes, block_index: int) -> bytes:
    return debug_keystream(key16, block_index, 16)

def crypt_stream(hdr: dict, data: bytes, stream_pos: int) -> bytes:
    if stream_pos % 16 or len(data) % 16:
        raise ValueError("crypt_stream needs 16-byte aligned position and length")

    if not data:
        return b""

    block_index = stream_pos // 16

    if hdr["release_type"] == PKG_RELEASE_TYPE_DEBUG:
        return get_backend().debug_crypt(
            hdr["qa_digest"],
            block_index,
            data,
        )

    ctr_val = (
        int.from_bytes(hdr["iv"], "big") + block_index
    ) & ((1 << 128) - 1)

    ctr = Counter.new(
        128,
        initial_value=ctr_val,
        allow_wraparound=True,
    )

    return AES.new(
        PS3_NPDRM_KEY,
        AES.MODE_CTR,
        counter=ctr,
    ).encrypt(data)

def debug_digest_blocks(header: bytes, meta_packets: bytes) -> tuple[bytes, bytes]:
    hdr_sha = hashlib.sha1(header).digest()[3:19]
    meta_sha = hashlib.sha1(meta_packets).digest()[3:19]
    pad_enc = debug_keystream(meta_sha, 0, 0x30)
    pad_enc2 = bytes(a ^ b for a, b in zip(pad_enc, debug_keystream(hdr_sha, 0, 0x30)))
    return hdr_sha + pad_enc2, meta_sha + pad_enc

def read_template(tpl_path: Path) -> dict:
    with open(tpl_path, 'rb') as f:
        hdr = read_header(f)
        f.seek(0)
        raw = f.read(HDR_SIZE)
        (_magic, revision, pkg_type, meta_off, meta_cnt, meta_size, item_count,
         total_size, data_off, data_size, content_id_raw, digest, riv) = struct.unpack(HDR_FMT, raw)

        f.seek(meta_off)
        meta_blob = f.read(data_off - meta_off)

        items = read_items(f, hdr)
        order = [name for name, *_ in items]
        flags_by_name = {name: flags for name, _, _, flags in items}
        template_sfo = next((decrypt_region(f, hdr, off, size)
                            for name, off, size, _ in items
                            if name.upper() == "PARAM.SFO"), None)

    return dict(scratch=False, revision=revision, pkg_type=pkg_type, meta_off=meta_off,
                meta_cnt=meta_cnt, meta_size=meta_size, total_size=total_size,
                data_off=data_off, data_size=data_size, content_id_raw=content_id_raw,
                digest=digest, riv=riv, meta_blob=meta_blob, order=order, flags=flags_by_name, sfo_data=template_sfo)

def scratch_template(s: PkgSettings) -> dict:
    if not CONTENT_ID_RE.match(s.content_id):
        raise ValueError("Content ID must look like 'UP0001-BLUS30001_00-MYHOMEBREW000000' "
                         "(6 chars - 9 chars _ 2 digits - 16 chars)")
    flags = {'USRDIR/EBOOT.BIN': TYPE_OVERWRITE | TYPE_NPDRM_SELF} if s.eboot_is_npdrm_self else {}
    return dict(scratch=True, revision=PKG_RELEASE_TYPE_DEBUG, pkg_type=PKG_TYPE_PS3,
                meta_off=0xC0, meta_cnt=5, meta_size=0x80, total_size=0, data_off=0x140,
                data_size=0, content_id_raw=s.content_id.encode('ascii').ljust(0x30, b'\0'),
                digest=bytes(16), riv=bytes(16), meta_blob=None, order=[], flags=flags,
                settings=s)

def scratch_metadata_packets(s: PkgSettings, data_size: int) -> bytes:
    p = (struct.pack('>III', 1, 4, s.drm_type) +
         struct.pack('>III', 2, 4, s.content_type) +
         struct.pack('>III', 3, 4, s.package_flags) +
         struct.pack('>IIQ', 4, 8, data_size) +
         struct.pack('>IIHH', 5, 4, s.package_revision, s.package_version))
    assert len(p) == 0x40
    return p

def patch_metadata(blob: bytearray, tpl: dict, new_total: int, new_data: int, log) -> None:
    pos = 0
    for _ in range(tpl['meta_cnt']):
        if pos + 8 > len(blob):
            break
        pid, psz = struct.unpack_from('>II', blob, pos)
        if pid == 0x04 and psz == 8:
            old = struct.unpack_from('>Q', blob, pos + 8)[0]
            if old == tpl['total_size']:
                struct.pack_into('>Q', blob, pos + 8, new_total)
            elif old == tpl['data_size']:
                struct.pack_into('>Q', blob, pos + 8, new_data)
            else:
                log(f"NOTE: metadata size packet ({old:#x}) matches neither total_size nor "
                    f"data_size of the template; left unchanged.\n")
        pos += 8 + psz

def _walk_sorted(root: Path, prefix: str = '') -> list[tuple[str, Path, bool]]:
    entries = sorted(os.scandir(root), key=lambda e: e.name)
    out = [(prefix + entry.name, Path(entry.path), False) for entry in entries if not entry.is_dir()]
    for entry in entries:
        if entry.is_dir():
            out.append((prefix + entry.name, Path(entry.path), True))
            out.extend(_walk_sorted(Path(entry.path), prefix + entry.name + '/'))
    return out

def collect_repack_items(src_dir: Path, tpl_order: list[str], generated_sfo: bytes | None = None) -> list[tuple[str, Path | None, bool]]:
    walked = _walk_sorted(src_dir)
    if generated_sfo is not None:
        walked = [item for item in walked if item[0] != "PARAM.SFO"]
        walked.append(("PARAM.SFO", None, False))

    if not tpl_order:
        return walked
    by_name = {name: (name, path, is_dir) for name, path, is_dir in walked}
    ordered = [by_name[name] for name in tpl_order if name in by_name]
    seen = {name for name, _, _ in ordered}
    return ordered + [item for item in walked if item[0] not in seen]

def _pack_hdr(revision, pkg_type, tpl, n_items, total, data_size, content_id_raw, digest, riv) -> bytes:
    return struct.pack(HDR_FMT, PKG_MAGIC, revision, pkg_type, tpl['meta_off'], tpl['meta_cnt'],
                       tpl['meta_size'], n_items, total, tpl['data_off'], data_size,
                       content_id_raw, digest, riv)

def item_chunks(name, path, size, generated_sfo):
    if path is None:
        yield generated_sfo
        return
    read = 0
    with open(path, 'rb') as src:
        while read < size:
            chunk = src.read(min(CRYPT_CHUNK, size - read))
            if not chunk:
                raise IOError(f"'{name}' shrank while packing")
            read += len(chunk)
            if len(chunk) % 16 and read < size:
                raise IOError(f"short read on '{name}'")
            yield chunk

def repack_pkg(src_dir: Path, template_pkg: Path | None, out_pkg: Path, settings: PkgSettings | None = None,
               progress_cb=None, log_cb=None, cancel_flag=None, content_id: str | None = None,
               generated_sfo: bytes | None = None, *, verified_inputs=None,
               writer_executor=None) -> None:
    if writer_executor is not None and verified_inputs is None:
        raise ValueError("Writer executor requires verified inputs")
    def log(msg):
        if log_cb:
            log_cb(msg)

    if template_pkg is not None:
        tpl = read_template(template_pkg)
        if is_path_pkg(tpl['order']):
            raise ValueError("Path-traversal (pypkg) PKGs can't be used as a template.")
    elif settings is not None:
        tpl = scratch_template(settings)
    else:
        raise ValueError("Give either a template PKG or PkgSettings.")

    if template_pkg is not None and content_id:
        if not CONTENT_ID_RE.match(content_id):
            raise ValueError("Content ID must be in the format: 'UP0001-BLUS12345_00-MYHOMEBREW000000' "
                             "(6 chars - 9 chars _ 2 digits - 16 chars)")
        new_raw = content_id.encode('ascii').ljust(0x30, b'\0')
        if new_raw != tpl['content_id_raw']:
            old_cid = tpl['content_id_raw'].rstrip(b'\0').decode('ascii', 'replace')
            log(f"Content ID changed: {old_cid} -> {content_id}\n")
            if tpl['revision'] != PKG_RELEASE_TYPE_DEBUG:
                log("WARNING: Content ID modified. The template is a retail (finalized) PKG. "
                    "Its license and NPDRM content are tied to the original Content ID, "
                    "so the repacked PKG may not install or run correctly.\n")
            if title_id_from_content_id(old_cid) != title_id_from_content_id(content_id):
                log("NOTE: Title ID part changed, but the template's metadata packets "
                    "still contain the original title ID.\n")
            tpl['content_id_raw'] = new_raw

    scratch = tpl['scratch']
    revision = tpl['revision']
    debug = revision == PKG_RELEASE_TYPE_DEBUG

    if verified_inputs is None:
        items = collect_repack_items(src_dir, tpl['order'], generated_sfo)
        chunks = item_chunks
    else:
        if scratch or generated_sfo is not None or content_id is not None:
            raise ValueError("Verified inputs require the unchanged template")
        items = [(entry.name, None, entry.is_directory) for entry in verified_inputs.entries]
        approved = {entry.name: entry for entry in verified_inputs.entries}

        def chunks(name, path, size, sfo):
            size_limit = writer_executor.allocation.chunk_size if writer_executor else CRYPT_CHUNK
            return verified_inputs.chunks(name, size_limit)

    if not items:
        raise ValueError("Source folder is empty.")
    present = {name for name, _, _ in items}
    for item in tpl['order']:
        if item not in present:
            log(f"NOTE: '{item}' is in the template but not in the folder - dropped.\n")

    names_raw = [n.encode('utf-8') for n, _, _ in items]
    pos = len(items) * ITEM_RECORD_SIZE
    name_offs = []
    for name in names_raw:
        name_offs.append(pos)
        pos += align16(len(name))

    records, sizes = [], []
    for (name, path, is_dir), n_off, nr in zip(items, name_offs, names_raw):
        default = TYPE_OVERWRITE | (FLAG_DIR if is_dir else TYPE_RAW)
        old = tpl['flags'].get(name)
        flags = old if old is not None and ((old & 0xFF) == FLAG_DIR) == is_dir else default
        if verified_inputs is None:
            size = 0 if is_dir else (len(generated_sfo) if path is None else path.stat().st_size)
        else:
            if old != approved[name].flags or flags != old:
                raise ValueError(f"Template flags changed for {name}")
            size = approved[name].size
        records.append(struct.pack(ITEM_FMT, n_off, len(nr), pos, size, flags, 0))
        sizes.append(size)
        if not is_dir:
            pos += align16(size)
    data_size = pos
    total_size = tpl['data_off'] + data_size + PKG_FOOTER_SIZE
    table_blob = b''.join(records) + b''.join(nr + bytes(align16(len(nr)) - len(nr)) for nr in names_raw)
    work_total = max(sum(sizes) * (2 if debug else 1), 1)
    work_done = 0

    def tick(n):
        nonlocal work_done
        work_done += n
        if progress_cb:
            progress_cb(work_done, work_total)

    if debug:
        qa = hashlib.sha1()
        for (name, path, is_dir), size in zip(items, sizes):
            if is_dir:
                continue
            for chunk in chunks(name, path, size, generated_sfo):
                if cancel_flag is not None and cancel_flag.is_set():
                    raise InterruptedError("Cancelled")
                qa.update(chunk)
                tick(len(chunk))
        qa.update(_pack_hdr(revision, tpl['pkg_type'], tpl, len(items), total_size, data_size,
                            bytes(0x30), bytes(16), bytes(16)))
        qa.update(table_blob)
        qa_digest = qa.digest()[:16]
        riv = get_debug_keystream_block(qa_digest, 0xFFFFFFFFFFFFFFFF) if scratch else tpl['riv']
    else:
        qa_digest, riv = tpl['digest'], tpl['riv']

    new_hdr = _pack_hdr(revision, tpl['pkg_type'], tpl, len(items), total_size, data_size,
                        tpl['content_id_raw'], qa_digest, riv)

    if scratch:
        meta_packets = scratch_metadata_packets(tpl['settings'], data_size)
    else:
        blob = bytearray(tpl['meta_blob'])
        patch_metadata(blob, tpl, total_size, data_size, log)
        if tpl['meta_size'] != len(blob) or len(blob) <= PKG_DIGEST_BLOCK:
            raise ValueError("Unexpected metadata layout in template.")
        meta_packets = bytes(blob[:-PKG_DIGEST_BLOCK])

    if debug:
        hdr_digest, meta_digest = debug_digest_blocks(new_hdr, meta_packets)
    else:
        rtlDigestBlockHdr = bytes(PKG_DIGEST_BLOCK - 8) + hashlib.sha1(new_hdr).digest()[-8:]
        rtlDigestBlockMeta = bytes(PKG_DIGEST_BLOCK - 8) + hashlib.sha1(meta_packets).digest()[-8:]
        hdr_digest, meta_digest = rtlDigestBlockHdr, rtlDigestBlockMeta

    crypto_hdr = dict(release_type=revision, iv=riv, qa_digest=qa_digest)
    tmp = out_pkg.with_name(out_pkg.name + '.tmp')
    sha = hashlib.sha1(usedforsecurity=False)
    stream_pos = 0

    try:
        with open(tmp, 'wb') as out:
            def emit(b: bytes):
                out.write(b)
                sha.update(b)

            def emit_plain(plain: bytes):
                nonlocal stream_pos
                plain += bytes(-len(plain) % 16)
                emit(crypt_stream(crypto_hdr, plain, stream_pos))
                stream_pos += len(plain)

            emit(new_hdr)
            emit(hdr_digest)
            emit(meta_packets)
            emit(meta_digest)
            if out.tell() != tpl['data_off']:
                raise ValueError("Header/metadata size doesn't line up with data_offset.")

            emit_plain(table_blob)

            def payloads():
                for (name, path, is_dir), size in zip(items, sizes):
                    if is_dir:
                        continue
                    log(f"PACKING FILE: {name} ({size / 1024:,.1f} KB)\n")
                    yield from chunks(name, path, size, generated_sfo)

            def jobs(position):
                with closing(payloads()) as source:
                    for chunk in source:
                        yield position, chunk
                        position += align16(len(chunk))

            def transform(job):
                position, chunk = job
                padded = chunk + bytes(-len(chunk) % 16)
                return crypt_stream(crypto_hdr, padded, position), len(chunk)

            if writer_executor is None or writer_executor.allocation.workers <= 1:
                with closing(payloads()) as source:
                    for chunk in source:
                        if cancel_flag is not None and cancel_flag.is_set():
                            raise InterruptedError("Cancelled")
                        emit_plain(chunk)
                        tick(len(chunk))
            else:
                # Only the producer advances input streams. Emit and hash in submission order.
                with closing(jobs(stream_pos)) as tasks:
                    with writer_executor.map_ordered(
                        transform, tasks, cancel_event=cancel_flag
                    ) as results:
                        for encoded, length in results:
                            emit(encoded)
                            stream_pos += len(encoded)
                            tick(length)

            if stream_pos != data_size:
                raise ValueError(f"Internal layout error: wrote {stream_pos:#x}, expected {data_size:#x}")

            if scratch:
                out.write(bytes(PKG_FOOTER_SIZE))
            else:
                emit(bytes(PKG_DIGEST_BLOCK))
                out.write(sha.digest() + bytes(12))

        os.replace(tmp, out_pkg)

    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise

def find_pkg_files(root: Path) -> list[Path]:
    pkgs = []
    for dirpath, dirs, files in os.walk(root):
        for fname in files:
            p = Path(dirpath) / fname
            if p.suffix.lower() != '.pkg':
                continue
            pkgs.append(p)
    return sorted(pkgs)

def is_path_pkg(items_names: list[str]) -> bool:
    for name in items_names:
        if name.startswith('../') or name.startswith('..\\'):
            return True
    return False

def resolve_path_pkg_dest(raw_name: str, dest_root: Path) -> Path | None:
    name = raw_name.replace('\\', '/')
    parts = [p for p in name.split('/') if p]
    resolved = []

    for part in parts:
        if part == '..':
            if resolved:
                resolved.pop()
        elif part != '.':
            resolved.append(part)

    if not resolved:
        return None

    result = dest_root.joinpath(*resolved)

    try:
        result.resolve().relative_to(dest_root.resolve())
    except ValueError:
        return None

    return result

