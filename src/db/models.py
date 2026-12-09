from sqlalchemy import create_engine, Column, Integer, String, DateTime, Float, Date, Text, UniqueConstraint
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.exc import IntegrityError
from datetime import datetime
import os
from pathlib import Path

Base = declarative_base()

class Match(Base):
    __tablename__ = 'matches'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    external_id = Column(String(100), unique=True, nullable=False, index=True)
    league = Column(String(50), nullable=False, index=True)
    season = Column(String(20), nullable=False, index=True)
    match_date = Column(Date, nullable=False, index=True)
    match_time = Column(String(10))
    home_team = Column(String(100), nullable=False)
    away_team = Column(String(100), nullable=False)
    home_score = Column(Integer)
    away_score = Column(Integer)
    ht_home_score = Column(Integer)
    ht_away_score = Column(Integer)
    home_shots = Column(Integer)
    away_shots = Column(Integer)
    home_shots_on_target = Column(Integer)
    away_shots_on_target = Column(Integer)
    home_corners = Column(Integer)
    away_corners = Column(Integer)
    home_fouls = Column(Integer)
    away_fouls = Column(Integer)
    home_yellow_cards = Column(Integer)
    away_yellow_cards = Column(Integer)
    home_red_cards = Column(Integer)
    away_red_cards = Column(Integer)
    home_odds = Column(Float)
    draw_odds = Column(Float)
    away_odds = Column(Float)
    result = Column(String(1))  # H, D, A
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    __table_args__ = (
        UniqueConstraint('external_id', name='uq_match_external_id'),
    )
    
    def __repr__(self):
        return f"<Match {self.home_team} vs {self.away_team} on {self.match_date}>"

def get_engine(db_path: str = None):
    if db_path is None:
        db_path = os.path.join(Path(__file__).parent.parent.parent, 'data', 'matches.db')
    db_dir = os.path.dirname(db_path)
    os.makedirs(db_dir, exist_ok=True)
    return create_engine(f'sqlite:///{db_path}', echo=False)

def get_session(db_path: str = None):
    engine = get_engine(db_path)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    return Session()

def init_db(db_path: str = None):
    engine = get_engine(db_path)
    Base.metadata.create_all(engine)
    return engine