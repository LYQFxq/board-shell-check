"""Verify the signed release manifest through the Windows CNG provider."""
from __future__ import annotations

import base64
import ctypes as ct
import hashlib
import sys

# Windows BCRYPT_RSAPUBLIC_BLOB, exported by the independent release tool.
PUBLIC = "UlNBMQAMAAADAAAAgAEAAAAAAAAAAAAAAQABv5uwPkrSzKrzP9MeqWgExVTEGQSp3S6mIKa6Q2kxMZuUBaCwJWIxOl6By+MF6SmjOyPmucRYPER4Vtn7jyRvPaCh66gpefGFCJdSjOWpud3xOWQcVbgFWP51aOHfBVbD7QveuV8mQ31Ov4eW+AeoDMBV7cR6v+10h8bkB+whRJWY9+ieOPqCv0FVe2/lRhHP6SeOGf11sFSHgM4chdpydNjOHTG8OxbISVKzCJaPCi67jaV1YcJ3UeWo+OAdIUFMgOO86avekhLqiNLtocKqEGdzx/JtYRFTYVX9zV5MHG0b2PCHxCkku6w42WpDH/zVtdVi/vudi5TfQVYAEqhmyk2//zU+ZgLB2ke94T+z3Dq+7s0MkAigGQByKt2KuvktpdFYdCboYwkNEKXoCaydNJfrxQlJ3veUE4wsDd8u/ldh+Q+9ekTaxfP40DGiJFqLP0aP7+3Gye81RY77SInHC+PxLecFdULWGuuXod6BJCx+6tT6h30ah/MPJqVTcsK5"


class _Padding(ct.Structure):
    _fields_ = [("pszAlgId",ct.c_wchar_p)]


def valid(message: bytes, signature: bytes) -> bool:
    """Fail closed without a Windows RSA provider or on any non-success status."""
    if sys.platform!="win32" or not isinstance(signature,bytes) or len(signature)!=384:
        return False
    api=ct.WinDLL("bcrypt.dll",winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    ptr,wide,size,data=ct.c_void_p,ct.c_wchar_p,ct.c_uint32,ct.c_char_p
    op=api.BCryptOpenAlgorithmProvider
    op.argtypes=[ct.POINTER(ptr),wide,wide,size]
    load=api.BCryptImportKeyPair
    load.argtypes=[ptr,ptr,wide,ct.POINTER(ptr),data,size,size]
    verify=api.BCryptVerifySignature
    verify.argtypes=[ptr,ptr,data,size,data,size,size]
    api.BCryptDestroyKey.argtypes=[ptr]
    api.BCryptCloseAlgorithmProvider.argtypes=[ptr,size]
    provider,key=ptr(),ptr()
    pub=base64.b64decode(PUBLIC,validate=True)
    try:
        if op(ct.byref(provider),"RSA",None,0)!=0:
            return False
        if load(provider,None,"RSAPUBLICBLOB",ct.byref(key),pub,len(pub),0)!=0:
            return False
        digest=hashlib.sha256(message).digest()
        return verify(key,ct.byref(_Padding("SHA256")),digest,len(digest),signature,
                      len(signature),2)==0  # BCRYPT_PAD_PKCS1
    finally:
        if key.value:
            api.BCryptDestroyKey(key)
        if provider.value:
            api.BCryptCloseAlgorithmProvider(provider,0)
