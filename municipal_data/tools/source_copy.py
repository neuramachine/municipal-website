"""Copy source bytes to an independent file, sharing storage when supported."""
from pathlib import Path
import ctypes
import errno
import os
import shutil
import sys


def _copy_metadata(source, target):
    if sys.platform == 'darwin':
        # This Python build has no os xattr functions, so copystat alone would
        # omit extended attributes. Use the same checked native metadata copy
        # after both cloning and the portable data-copy fallback.
        lib = ctypes.CDLL(None, use_errno=True)
        metadata = lib.copyfile
        metadata.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
        metadata.restype = ctypes.c_int
        if metadata(os.fsencode(source.resolve()), os.fsencode(target), None, 7) != 0:
            number = ctypes.get_errno()
            raise OSError(number, os.strerror(number))
    else:
        shutil.copystat(source, target)


def copy_source(source, target):
    source, target = Path(source), Path(target)
    if target.exists() or target.is_symlink():
        raise FileExistsError(str(target))
    created_inode = None
    try:
        # The native operation and metadata flags have already been checked on
        # known-byte fixtures. Clones are independent files, not hard links.
        if sys.platform == 'darwin' and source.is_file() and not source.is_symlink():
            lib = ctypes.CDLL(None, use_errno=True)
            clone = lib.clonefile
            clone.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
            clone.restype = ctypes.c_int
            if clone(os.fsencode(source), os.fsencode(target), 1) == 0:
                created_inode = target.stat().st_ino
                _copy_metadata(source, target)
                assert source.stat().st_ino != target.stat().st_ino
                return 'native_clone'
            number = ctypes.get_errno()
            if number not in {errno.EXDEV, errno.ENOTSUP, errno.EOPNOTSUPP}:
                raise OSError(number, os.strerror(number), str(target))
            if target.exists() or target.is_symlink():
                raise RuntimeError('Unsupported clone left a target; preserve it for inspection')
        # Keep the previous portable-copy behavior for links or filesystems
        # without cloning. Exclusive creation prevents overwriting another file.
        with source.open('rb') as original, target.open('xb') as copied:
            created_inode = os.fstat(copied.fileno()).st_ino
            shutil.copyfileobj(original, copied, length=1024 * 1024)
        _copy_metadata(source, target)
        return 'portable_copy'
    except Exception:
        # Only remove the exact file created by this call, never an existing or
        # subsequently replaced destination. The original is always untouched.
        if created_inode is not None and target.exists() and not target.is_symlink() and target.stat().st_ino == created_inode:
            target.unlink()
        raise
