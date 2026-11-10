"""Explicit local image allowlist for the offline dashboard; no URL fetching."""
from pathlib import Path

from .common import checksum, digest, fields, identifier, local_file, read_json, require

MAX_IMAGE_BYTES = 5 * 1024 * 1024


def read_image(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(MAX_IMAGE_BYTES + 1)
    require(len(raw) <= MAX_IMAGE_BYTES, 'image exceeds 5 MiB')
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        mime = 'image/png'
    elif raw.startswith(b'\xff\xd8\xff'):
        mime = 'image/jpeg'
    elif raw.startswith(b'RIFF') and raw[8:12] == b'WEBP':
        mime = 'image/webp'
    else:
        require(False, 'only JPEG, PNG and WebP images are supported')
    return mime, raw


def load_media(path, snapshot, context):
    if path is None:
        return {}, None
    manifest, sha = read_json(path)
    fields(manifest, 'schemaVersion inputSnapshotSha256 feedImages profileImages', 'media manifest')
    require(manifest['schemaVersion'] == 'local-media-v1', 'unsupported media manifest')
    require(manifest['inputSnapshotSha256'] == snapshot.manifest_sha256, 'media snapshot mismatch')
    root = Path(path).parent.resolve()
    images = {}
    for key, id_key, allowed, route in (
        ('feedImages', 'feedId', {f['feedId'] for f in snapshot.feeds}, 'feed'),
        ('profileImages', 'userId', {u['userId'] for u in context['users']}, 'profile')):
        require(isinstance(manifest[key], list), 'media entries must be an array')
        for row in manifest[key]:
            fields(row, f'{id_key} path sha256', 'media entry')
            checksum(row['sha256'], 'media.sha256')
            uid = identifier(row[id_key], id_key)
            require(uid in allowed, 'media ID absent from input')
            url = f'/media/{route}/{uid}'
            require(url not in images, 'duplicate media ID')
            target = local_file(root, row['path'])
            # Copy validated bytes into a bounded map, so later file/symlink changes
            # cannot expose arbitrary filesystem contents through the dashboard.
            mime, raw = read_image(target)
            require(digest(raw) == row['sha256'], 'media checksum mismatch')
            images[url] = (mime, raw)
            require(sum(len(value[1]) for value in images.values()) <= 64 * 1024 * 1024,
                    'local preview images exceed 64 MiB; use a smaller sample')
    return images, sha
