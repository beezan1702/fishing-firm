import logging
import os
from datetime import datetime

from fastapi import FastAPI, Depends, Form, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import create_engine, Column, Integer, String, Float, ForeignKey, DateTime
from sqlalchemy.orm import declarative_base, sessionmaker, relationship, Session
from starlette.middleware.sessions import SessionMiddleware
import bcrypt

# --- 1. ЛОГИРОВАНИЕ ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler("app.log"), logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

# --- 2. БАЗА ДАННЫХ (SQLite) ---
DATABASE_URL = "sqlite:///./database.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

# Модели (3 связанные сущности)
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True)
    password_hash = Column(String)

class Vessel(Base): # Катер
    __tablename__ = "vessels"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    trips = relationship("Trip", back_populates="vessel")

class Trip(Base): # Рейс
    __tablename__ = "trips"
    id = Column(Integer, primary_key=True)
    vessel_id = Column(Integer, ForeignKey("vessels.id"))
    status = Column(String, default="active")
    total_weight = Column(Float, default=0.0)
    vessel = relationship("Vessel", back_populates="trips")

# Создаем таблицы при запуске
Base.metadata.create_all(bind=engine)

# --- 3. ПРИЛОЖЕНИЕ И СЕССИИ ---
app = FastAPI(title="Fishing Firm Simple")
app.add_middleware(SessionMiddleware, secret_key="super-secret-key")
templates = Jinja2Templates(directory="templates")

def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()

# --- 4. АВТОРИЗАЦИЯ ---
@app.get("/register")
def register_form(request: Request):
    return templates.TemplateResponse(request=request, name="login.html", context={"title": "Регистрация", "action": "/register"})

@app.post("/register")
def register(request: Request, username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == username).first():
        return templates.TemplateResponse(request=request, name="login.html", context={"error": "Логин занят", "action": "/register"})
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    db.add(User(username=username, password_hash=hashed))
    db.commit()
    return RedirectResponse("/login", status_code=303)

@app.get("/login")
def login_form(request: Request):
    return templates.TemplateResponse(request=request, name="login.html", context={"title": "Вход", "action": "/login"})

@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == username).first()
    if not user or not bcrypt.checkpw(password.encode(), user.password_hash.encode()):
        return templates.TemplateResponse(request=request, name="login.html", context={"error": "Неверный логин/пароль", "action": "/login"})
    request.session["user_id"] = user.id
    return RedirectResponse("/", status_code=303)

@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login")

# --- 5. ВЕБ-ИНТЕРФЕЙС И БИЗНЕС-ПРАВИЛО ---
@app.get("/", response_class=HTMLResponse)
def index(request: Request, db: Session = Depends(get_db)):
    if "user_id" not in request.session:
        return RedirectResponse("/login")
    
    # Создадим тестовый катер, если база пуста
    if not db.query(Vessel).first():
        db.add(Vessel(name="Альбатрос")); db.commit()
    
    trips = db.query(Trip).all()
    vessels = db.query(Vessel).all()
    return templates.TemplateResponse(request=request, name="index.html", context={"trips": trips, "vessels": vessels})

@app.post("/trip/create")
def create_trip(request: Request, vessel_id: int = Form(...), db: Session = Depends(get_db)):
    if "user_id" not in request.session: return RedirectResponse("/login")
    db.add(Trip(vessel_id=vessel_id, status="active")); db.commit()
    logger.info(f"Создан рейс для катера {vessel_id}")
    return RedirectResponse("/", status_code=303)

@app.post("/trip/close/{trip_id}")
def close_trip(trip_id: int, request: Request, db: Session = Depends(get_db)):
    if "user_id" not in request.session: return RedirectResponse("/login")
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    
    # БИЗНЕС-ПРАВИЛО: Рейс нельзя закрыть, если total_weight <= 0
    if trip.total_weight <= 0:
        logger.error(f"Попытка закрыть пустой рейс {trip_id}")
        raise HTTPException(status_code=400, detail="Нельзя закрыть рейс без улова!")
        
    trip.status = "closed"
    db.commit()
    return RedirectResponse("/", status_code=303)

# --- 6. HTTP API и HEALTH-CHECK ---
@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/api/trips")
def api_trips(db: Session = Depends(get_db)):
    return [{"id": t.id, "vessel": t.vessel.name, "status": t.status, "weight": t.total_weight} for t in db.query(Trip).all()]