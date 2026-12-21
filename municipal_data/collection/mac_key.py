"""Opt-in storage for the local desk. Never pass key bytes on a command line."""
import ctypes as C
import re
import sys

_SERVICE = b'Municipal Collection Desk'


def _check(status):
    if status:
        raise ValueError(f'Mac Keychain unavailable ({status}). Unlock the login keychain and retry.')


def _libraries(ref):
    if sys.platform != 'darwin' or not re.fullmatch(r'mac-[A-Za-z0-9_-]{43}', ref):
        raise ValueError('A valid Mac Keychain reference is required.')
    return (C.CDLL('/System/Library/Frameworks/Security.framework/Security'),
            C.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation'))


def save(ref, key):
    security, _ = _libraries(ref)
    # The user's default keychain is the login keychain. Never overwrite another entry.
    _check(security.SecKeychainAddGenericPassword(
        None, len(_SERVICE), _SERVICE, len(ref), ref.encode(), len(key), key.encode(), None))


def lookup(ref, *, remove=False, replacement=None):
    security, core = _libraries(ref)
    size, data, item = C.c_uint32(), C.c_void_p(), C.c_void_p()
    status = security.SecKeychainFindGenericPassword(
        None, len(_SERVICE), _SERVICE, len(ref), ref.encode(),
        None if remove else C.byref(size), None if remove else C.byref(data), C.byref(item))
    if status == -25300:  # errSecItemNotFound
        return None
    _check(status)
    try:
        if remove:
            _check(security.SecKeychainItemDelete(item))
            return None
        if replacement is not None:
            encoded=replacement.encode('ascii')
            _check(security.SecKeychainItemModifyAttributesAndData(item,None,len(encoded),encoded))
            return True
        return C.string_at(data, size.value).decode('ascii')
    finally:
        if data:
            security.SecKeychainItemFreeContent(None, data)
        core.CFRelease.restype = None
        core.CFRelease(item)
