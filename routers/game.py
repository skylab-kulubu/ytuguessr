import math

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from schemas.game import StartGameRequest, GuessRequest
from core.database import SessionLocal
from core.config import settings
from core.errors import AppError
from models.models import Event, User, Guess, Location
from services.game_logic import get_random_locations, calculate_score
from core.utils import create_jwt, decode_jwt, finite, haversine
from services.names import leaderboard_name

router = APIRouter()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def event_status(event, now):
    if now < event.starts_at:
        return "upcoming"
    if now >= event.ends_at:
        return "ended"
    return "active"

def event_info(event, now):
    return {
        "slug": event.slug,
        "name": event.name,
        "starts_at": event.starts_at,
        "ends_at": event.ends_at,
        "status": event_status(event, now),
    }

@router.post("/start")
def start_game(data: StartGameRequest, request: Request, db: Session = Depends(get_db)):
    user = None

    if data.again:
        try:
            current_user = decode_jwt(request, db)
        except AppError:
            raise AppError("session_invalid", 401, "Oturum geçersiz.")

        if not current_user.completed:
            raise AppError("game_in_progress", 400, "Oyun tamamlanmadan tekrar başlatılamaz.")

        user = User(
            email=current_user.email,
            show_name=current_user.show_name,
            ip_address=request.client.host,
            score=0.0,
            completed=False
        )
    else:
        if not data.school_mail:
            raise AppError("school_mail_required", 400, "Okul maili gereklidir.")

        email = data.school_mail.lower()

        if email not in settings.VALID_EMAILS:
            raise AppError("school_mail_invalid", 400, "Sadece geçerli okul mailleri ile giriş yapılabilir.")
        
        user = User(
            email=email,
            show_name=data.show_name,
            ip_address=request.client.host,
            score=0.0,
            completed=False
        )

    db.add(user)
    db.commit()
    db.refresh(user)

    locations = get_random_locations(db)
    for loc in locations:
        db.add(Guess(user_id=user.id, location_id=loc.id))
    db.commit()

    token = create_jwt(user.id)
    
    response = JSONResponse(content={"message": "Oyun başlatıldı."})
    response.set_cookie(
        key="session",
        value=token,
        httponly=True,
        secure=True,
        samesite="lax",
        max_age=2592000
    )
    return response

@router.post("/next")
def get_next_location(request: Request, db: Session = Depends(get_db)):
    user = decode_jwt(request, db)
    now = datetime.now(timezone.utc).timestamp()

    guess = (
        db.query(Guess)
        .filter_by(user_id=user.id, distance=None)
        .filter(Guess.started_at.isnot(None))
        .first()
    )

    if not guess:
        guess = (
            db.query(Guess)
            .filter_by(user_id=user.id, distance=None)
            .order_by(Guess.id.asc())
            .first()
        )
        if not guess:
            return {"message": "Tüm konumlar işaretlendi."}
        guess.started_at = now
        db.commit()

    location = db.query(Location).filter_by(id=guess.location_id).first()
    time_left = max(0, settings.QUESTION_DURATION - (now - guess.started_at))

    total_answered = db.query(Guess).filter(Guess.user_id == user.id, Guess.distance != None).count()
    question_number = total_answered + 1

    return {
        "question_number": question_number,
        "image_url": location.image_url,
        "time_left": time_left
    }

@router.post("/guess")
def make_guess(data: GuessRequest, request: Request, db: Session = Depends(get_db)):
    user = decode_jwt(request, db)

    guess = (
        db.query(Guess)
        .filter_by(user_id=user.id, distance=None)
        .order_by(Guess.id.asc())
        .first()
    )

    if not guess:
        raise AppError("no_locations_left", 400, "Tahmin yapılacak konum kalmadı.")

    if guess.started_at is None:
        raise AppError("question_not_started", 400, "Soru başlatılmadan tahmin yapılamaz.")

    location = db.query(Location).filter_by(id=guess.location_id).first()
    now = datetime.now(timezone.utc).timestamp()

    score = 0
    distance = -1
    duration = now - guess.started_at

    if duration <= settings.QUESTION_DURATION:
        distance = haversine(data.latitude, data.longitude, location.lat, location.lng)
        score = calculate_score(distance, duration)
        if not (math.isfinite(distance) and math.isfinite(score)):
            distance, score = -1, 0

    guess.guessed_lat = data.latitude
    guess.guessed_lng = data.longitude
    guess.distance = distance
    guess.time_taken = duration
    guess.score = score
    user.score = finite(user.score) + score
    db.commit()
    db.refresh(user)

    total_answered = db.query(Guess).filter(Guess.user_id == user.id, Guess.distance != None).count()
    if total_answered >= settings.LOCATION_COUNT:
        user.completed = True
        # Event leaderboards count a game by when its last guess was made.
        user.completed_at = datetime.now(timezone.utc)
        db.commit()

    return {
        "question_number": total_answered,
        "current_score": user.score,
        "earned_score": score,
        "distance_km": distance,
        "actual_lat": location.lat,
        "actual_lng": location.lng,
        "time_sec": duration
    }

@router.get("/status")
def game_status(request: Request, db: Session = Depends(get_db)):
    try:
        user = decode_jwt(request, db)
    except AppError:
        return {"has_active_game": False}

    active_guess = (
        db.query(Guess)
        .filter_by(user_id=user.id)
        .filter(Guess.distance == None)
        .first()
    )

    has_active_game = active_guess is not None

    response = {
        "has_active_game": has_active_game,
        "email": user.email,
    }

    if has_active_game:
        total_answered = db.query(Guess).filter(
            Guess.user_id == user.id,
            Guess.distance != None
        ).count()

        response["current_score"] = finite(user.score)
        response["question_number"] = total_answered + 1

    return response

@router.get("/summary")
def get_summary(request: Request, db: Session = Depends(get_db)):
    user = decode_jwt(request, db)

    if not user.completed:
        raise AppError("game_not_finished", 400, "Kullanıcı oyunu henüz tamamlamamış.")

    guesses = (
        db.query(Guess)
        .filter_by(user_id=user.id)
        .filter(Guess.distance != None)
        .order_by(Guess.id.asc())
        .all()
    )

    total_distance = 0
    total_duration = 0
    total_score = 0

    details = []
    for g in guesses:
        clamped_time = min(g.time_taken, settings.QUESTION_DURATION)
        
        detail = {
            "distance_km": finite(g.distance, -1),
            "time_sec": clamped_time,
            "score": finite(g.score),
        }
        details.append(detail)
        if detail["distance_km"] != -1:
            total_distance += detail["distance_km"]
        total_duration += clamped_time
        total_score += detail["score"]

    return {
        "summary": {
            "total_distance_km": total_distance,
            "total_time_sec": total_duration,
            "total_score": total_score,
        },
        "guesses": details
    }

@router.get("/events")
def list_events(db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    events = db.query(Event).order_by(Event.starts_at.desc()).all()
    return {"events": [event_info(e, now) for e in events]}

@router.get("/leaderboard")
def get_leaderboard(
    request: Request,
    page: int = Query(1, ge=1, le=1_000_000),
    event: str | None = None,
    db: Session = Depends(get_db),
):
    try:
        current_user = decode_jwt(request, db)
    except AppError:
        current_user = None

    # Every query below uses the same filters. A score that is not a finite number is never ranked
    # (Postgres sorts NaN above infinity). With ?event=: only the games completed within the event's
    # window, each player's best of them.
    filters = [User.score > -math.inf, User.score < math.inf]
    selected_event = None
    if event is not None:
        selected_event = db.query(Event).filter(Event.slug == event).first()
        if selected_event is None:
            raise AppError("event_not_found", 404, "Etkinlik bulunamadı.")
        filters += [
            User.completed_at >= selected_event.starts_at,
            User.completed_at < selected_event.ends_at,
        ]

    page_size = settings.LEADERBOARD_PAGE_SIZE
    offset = (page - 1) * page_size

    subquery = (
        db.query(
            User.email,
            func.max(User.score).label("max_score")
        )
        .filter(User.completed == True, *filters)
        .group_by(User.email)
        .subquery()
    )

    users = (
        db.query(User)
        .join(
            subquery,
            (User.email == subquery.c.email) & (User.score == subquery.c.max_score)
        )
        .filter(*filters)
        .order_by(User.score.desc())
        .offset(offset)
        .limit(page_size)
        .all()
    )

    total_users = db.query(User.email).filter(User.completed == True, *filters).distinct().count()

    leaderboard = [
        {
            "name": leaderboard_name(user),
            "score": user.score,
            "is_me": current_user is not None and user.email == current_user.email
        }
        for user in users
    ]

    user_rank = None
    if current_user:
        best_score = (
            db.query(func.max(User.score))
            .filter(User.email == current_user.email, User.completed == True, *filters)
            .scalar()
        )
        if best_score is not None:
            higher_count = (
                db.query(User.email)
                .join(
                    subquery,
                    (User.email == subquery.c.email) & (User.score == subquery.c.max_score)
                )
                .filter(User.score > best_score, *filters)
                .count()
            )
            user_rank = higher_count + 1

    result = {
        "page": page,
        "total_pages": (total_users + page_size - 1) // page_size,
        "total_users": total_users,
        "leaderboard": leaderboard,
        "user_rank": user_rank
    }
    if selected_event is not None:
        result["event"] = event_info(selected_event, datetime.now(timezone.utc))
    return result

@router.get("/stats")
def get_stats(response: Response, db: Session = Depends(get_db)):
    # The deploy waits for this header (scripts/wait-for-commit.sh): the new version answers, and from the database.
    if settings.GIT_SHA:
        response.headers["X-Commit"] = settings.GIT_SHA

    total_games = db.query(func.count(User.id)).scalar()
    unique_users = db.query(func.count(func.distinct(User.email))).scalar()
    total_locations = db.query(func.count(Location.id)).scalar()

    return {
        "total_games": total_games,
        "unique_users": unique_users,
        "total_locations": total_locations,
    }
