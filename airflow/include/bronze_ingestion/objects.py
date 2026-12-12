"""Streaming integrity checks for immutable Bronze objects."""
import hashlib

CHUNK_SIZE = 1024 * 1024


def object_checksum(client, bucket, key):
    response = client.get_object(bucket, key)
    digest = hashlib.sha256()
    size = 0
    try:
        while chunk := response.read(CHUNK_SIZE):
            digest.update(chunk)
            size += len(chunk)
    finally:
        response.close()
        response.release_conn()
    return size, digest.hexdigest()
