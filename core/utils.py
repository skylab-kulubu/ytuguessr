import hmac
import math
import jwt
import time
from fastapi import Header, Query
from core.config import settings
from core.errors import AppError
from models.models import User

def haversine(lat1, lon1, lat2, lon2):
    R = 6371
    dLat = math.radians(lat2 - lat1)
    dLon = math.radians(lon2 - lon1)
    a = (math.sin(dLat/2)**2 +
         math.cos(math.radians(lat1)) *
         math.cos(math.radians(lat2)) *
         math.sin(dLon/2)**2)
    a = min(a, 1.0)  # rounding can push opposite points of the globe just past 1
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c

def finite(value, default=0.0):
    """The number itself, or the default for NaN and infinity (JSON cannot carry them) and for None."""
    return value if value is not None and math.isfinite(value) else default

def create_jwt(user_id):
    return jwt.encode({"id": user_id, "timestamp": time.time()}, settings.JWT_SECRET, algorithm="HS256")

def decode_jwt(request, db):
    try:
        token = request.cookies.get("session")
        if not token:
            raise AppError("token_missing", 401, "Token eksik.")
    
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
        user_id = payload.get("id")

        if not user_id:
            raise AppError("token_subject_missing", 401, "JWT içinde kullanıcı bilgisi bulunamadı.")

        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise AppError("user_not_registered", 401, "Kullanıcı sistemde kayıtlı değil.")

        return user
    except jwt.InvalidTokenError:
        raise AppError("token_invalid", 401, "Oturum doğrulaması başarısız.")
    
def verify_admin_key(x_admin_key: str | None = Header(None), key: str | None = Query(None)):
    """The key comes in the X-Admin-Key header; ?key= still works for existing callers."""
    given = x_admin_key if x_admin_key is not None else key
    if given is None:
        raise AppError("admin_key_required", 401, "Admin key gereklidir.")
    expected = settings.ADMIN_SECRET or ""
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        raise AppError("admin_key_invalid", 401, "Yetkisiz erişim.")
