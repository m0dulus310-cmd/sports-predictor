from sqlalchemy import create_engine, Column, Integer, String, DateTime, Float, Date, Text, UniqueConstraint, ForeignKey, Index, text
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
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
    league_api_id = Column(Integer, index=True)
    season = Column(String(20), nullable=False, index=True)
    stage = Column(String(40), index=True)   # e.g. League Phase, Play-offs, Round of 16, Quarter-finals, Semi-finals, Final
    leg = Column(Integer)                    # 1 or 2 for two-legged knockout ties, None otherwise
    match_date = Column(Date, nullable=False, index=True)
    match_time = Column(String(10))          # Kickoff time in Nigeria WAT (HH:MM)
    kickoff_utc = Column(DateTime)           # Exact UTC kickoff datetime for pre-kickoff checks
    fixture_status = Column(String(20))      # e.g. NS, 1H, HT, 2H, FT, AET, PEN, PST
    home_team = Column(String(100), nullable=False)
    away_team = Column(String(100), nullable=False)
    home_team_api_id = Column(Integer, index=True)
    away_team_api_id = Column(Integer, index=True)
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
    # Double chance odds (1X, X2, 12)
    dc_1x_odds = Column(Float)
    dc_x2_odds = Column(Float)
    dc_12_odds = Column(Float)
    # Over/Under 2.5 goals odds
    over_25_odds = Column(Float)
    under_25_odds = Column(Float)
    # Both Teams to Score odds
    btts_yes_odds = Column(Float)
    btts_no_odds = Column(Float)
    odds_updated_at = Column(DateTime)
    result = Column(String(1))  # H, D, A
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    __table_args__ = (
        UniqueConstraint('external_id', name='uq_match_external_id'),
        Index('ix_match_date_teams', 'match_date', 'home_team', 'away_team'),
    )
    
    def __repr__(self):
        return f"<Match {self.home_team} vs {self.away_team} on {self.match_date}>"


class TeamMatchStats(Base):
    __tablename__ = 'team_match_stats'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, ForeignKey('matches.id'), nullable=False, index=True)
    team_name = Column(String(100), nullable=False, index=True)
    is_home = Column(Integer, nullable=False)  # 1 for home, 0 for away
    
    # Last 5 matches
    l5_shots_on_target_for = Column(Float)
    l5_shots_on_target_against = Column(Float)
    l5_goals_for = Column(Float)
    l5_goals_against = Column(Float)
    l5_corners_for = Column(Float)
    l5_corners_against = Column(Float)
    l5_yellow_cards = Column(Float)
    l5_red_cards = Column(Float)
    l5_fouls_for = Column(Float)
    l5_fouls_against = Column(Float)
    l5_wins = Column(Integer)
    l5_draws = Column(Integer)
    l5_losses = Column(Integer)
    l5_over_25 = Column(Integer)  # count of matches with over 2.5 goals
    l5_btts = Column(Integer)     # count of matches where both teams scored
    
    # Last 10 matches
    l10_shots_on_target_for = Column(Float)
    l10_shots_on_target_against = Column(Float)
    l10_goals_for = Column(Float)
    l10_goals_against = Column(Float)
    l10_corners_for = Column(Float)
    l10_corners_against = Column(Float)
    l10_yellow_cards = Column(Float)
    l10_red_cards = Column(Float)
    l10_fouls_for = Column(Float)
    l10_fouls_against = Column(Float)
    l10_wins = Column(Integer)
    l10_draws = Column(Integer)
    l10_losses = Column(Integer)
    l10_over_25 = Column(Integer)
    l10_btts = Column(Integer)
    
    # Home/Away specific (last 10 home/away matches)
    home_l10_shots_on_target_for = Column(Float)
    home_l10_shots_on_target_against = Column(Float)
    home_l10_goals_for = Column(Float)
    home_l10_goals_against = Column(Float)
    home_l10_wins = Column(Integer)
    home_l10_draws = Column(Integer)
    home_l10_losses = Column(Integer)
    
    away_l10_shots_on_target_for = Column(Float)
    away_l10_shots_on_target_against = Column(Float)
    away_l10_goals_for = Column(Float)
    away_l10_goals_against = Column(Float)
    away_l10_wins = Column(Integer)
    away_l10_draws = Column(Integer)
    away_l10_losses = Column(Integer)
    
    # Data sufficiency & schedule congestion
    has_enough_data_l5 = Column(Integer, default=0)  # 1 if >=5 prior matches
    has_enough_data_l10 = Column(Integer, default=0)  # 1 if >=10 prior matches
    prior_matches_count = Column(Integer, default=0)
    days_rest = Column(Integer)                      # Days since team's previous match across all competitions
    
    created_at = Column(DateTime, default=datetime.utcnow)
    
    __table_args__ = (
        UniqueConstraint('match_id', 'team_name', name='uq_team_match_stats'),
        Index('ix_team_match_stats_team_date', 'team_name', 'match_id'),
    )
    
    match = relationship("Match", backref="team_stats")
    
    def __repr__(self):
        return f"<TeamMatchStats {self.team_name} match_id={self.match_id} l5={self.l5_wins}W-{self.l5_draws}D-{self.l5_losses}L>"


class PredictionLog(Base):
    __tablename__ = 'prediction_log'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, ForeignKey('matches.id'), nullable=False, index=True)
    prediction_date = Column(Date, nullable=False, index=True)
    bet_type = Column(String(50), nullable=False)
    pick = Column(String(50), nullable=False)
    confidence = Column(Float)
    tested_accuracy = Column(Float)
    sample_size = Column(Integer)
    odds = Column(Float)
    model_prob = Column(Float)
    bookmaker_prob = Column(Float)
    value_edge = Column(Float)
    is_value = Column(Integer, default=0)
    profit = Column(Float)
    reasons = Column(Text)  # JSON string
    status = Column(String(20), default='pending')  # pending, correct, incorrect, void
    result = Column(String(50))  # actual result when resolved
    model_version = Column(String(40))
    odds_snapshot_json = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime)
    
    __table_args__ = (
        UniqueConstraint('match_id', 'bet_type', 'prediction_date', name='uq_prediction_log'),
        Index('ix_prediction_log_status_date', 'status', 'prediction_date'),
    )
    
    match = relationship("Match", backref="predictions")
    
    def __repr__(self):
        return f"<PredictionLog {self.bet_type}: {self.pick} ({self.status})>"


class BasketballMatch(Base):
    __tablename__ = 'basketball_matches'

    id = Column(Integer, primary_key=True, autoincrement=True)
    external_id = Column(String(100), unique=True, nullable=False, index=True)
    league = Column(String(50), nullable=False, index=True)
    league_api_id = Column(Integer, index=True)
    season = Column(String(20), nullable=False, index=True)
    season_type = Column(String(30))  # Regular Season, Playoffs, etc.
    match_date = Column(Date, nullable=False, index=True)
    match_time = Column(String(10))          # Kickoff time in Nigeria WAT (HH:MM)
    kickoff_utc = Column(DateTime)           # Exact UTC kickoff datetime for pre-kickoff checks
    fixture_status = Column(String(20))      # e.g. NS, 1H, HT, 2H, FT, AET, PEN, PST
    home_team = Column(String(100), nullable=False)
    away_team = Column(String(100), nullable=False)
    home_team_api_id = Column(Integer, index=True)
    away_team_api_id = Column(Integer, index=True)

    # Final score (no draws in basketball; OT decides winner)
    home_score = Column(Integer)
    away_score = Column(Integer)
    result = Column(String(1))  # H or A

    # Points per quarter + overtime
    home_q1 = Column(Integer)
    home_q2 = Column(Integer)
    home_q3 = Column(Integer)
    home_q4 = Column(Integer)
    home_ot = Column(Integer)
    away_q1 = Column(Integer)
    away_q2 = Column(Integer)
    away_q3 = Column(Integer)
    away_q4 = Column(Integer)
    away_ot = Column(Integer)

    # Team box score stats - Home
    home_fgm = Column(Integer)
    home_fga = Column(Integer)
    home_fg_pct = Column(Float)
    home_3pm = Column(Integer)
    home_3pa = Column(Integer)
    home_3p_pct = Column(Float)
    home_ftm = Column(Integer)
    home_fta = Column(Integer)
    home_ft_pct = Column(Float)
    home_off_rebounds = Column(Integer)
    home_def_rebounds = Column(Integer)
    home_rebounds = Column(Integer)
    home_assists = Column(Integer)
    home_turnovers = Column(Integer)
    home_steals = Column(Integer)
    home_blocks = Column(Integer)
    home_fouls = Column(Integer)

    # Team box score stats - Away
    away_fgm = Column(Integer)
    away_fga = Column(Integer)
    away_fg_pct = Column(Float)
    away_3pm = Column(Integer)
    away_3pa = Column(Integer)
    away_3p_pct = Column(Float)
    away_ftm = Column(Integer)
    away_fta = Column(Integer)
    away_ft_pct = Column(Float)
    away_off_rebounds = Column(Integer)
    away_def_rebounds = Column(Integer)
    away_rebounds = Column(Integer)
    away_assists = Column(Integer)
    away_turnovers = Column(Integer)
    away_steals = Column(Integer)
    away_blocks = Column(Integer)
    away_fouls = Column(Integer)

    # Odds placeholders for later value-analysis stage
    home_odds = Column(Float)
    away_odds = Column(Float)
    spread_line = Column(Float)
    total_line = Column(Float)
    over_odds = Column(Float)
    under_odds = Column(Float)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint('external_id', name='uq_bball_match_external_id'),
        Index('ix_bball_match_date_teams', 'match_date', 'home_team', 'away_team'),
    )

    def __repr__(self):
        return f"<BasketballMatch {self.home_team} vs {self.away_team} on {self.match_date}>"


class BasketballTeamGameStats(Base):
    __tablename__ = 'basketball_team_game_stats'

    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, ForeignKey('basketball_matches.id'), nullable=False, index=True)
    team_name = Column(String(100), nullable=False, index=True)
    is_home = Column(Integer, nullable=False)  # 1 for home, 0 for away

    # Last 5 games (only earlier games)
    l5_pts_for = Column(Float)
    l5_pts_against = Column(Float)
    l5_rebounds = Column(Float)
    l5_assists = Column(Float)
    l5_turnovers = Column(Float)
    l5_fg_pct = Column(Float)
    l5_3p_pct = Column(Float)
    l5_wins = Column(Integer)
    l5_losses = Column(Integer)

    # Last 10 games (only earlier games)
    l10_pts_for = Column(Float)
    l10_pts_against = Column(Float)
    l10_rebounds = Column(Float)
    l10_assists = Column(Float)
    l10_turnovers = Column(Float)
    l10_fg_pct = Column(Float)
    l10_3p_pct = Column(Float)
    l10_wins = Column(Integer)
    l10_losses = Column(Integer)

    # Home/Away split (last 10 home or last 10 away games)
    home_l10_pts_for = Column(Float)
    home_l10_pts_against = Column(Float)
    home_l10_wins = Column(Integer)
    home_l10_losses = Column(Integer)

    away_l10_pts_for = Column(Float)
    away_l10_pts_against = Column(Float)
    away_l10_wins = Column(Integer)
    away_l10_losses = Column(Integer)

    # Rest & data sufficiency
    rest_days = Column(Integer)  # Days since team's previous completed game
    has_enough_data_l5 = Column(Integer, default=0)   # 1 if >=5 prior games
    has_enough_data_l10 = Column(Integer, default=0)  # 1 if >=10 prior games
    prior_matches_count = Column(Integer, default=0)

    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint('match_id', 'team_name', name='uq_bball_team_game_stats'),
        Index('ix_bball_team_stats_team_match', 'team_name', 'match_id'),
    )

    match = relationship("BasketballMatch", backref="team_stats")

    def __repr__(self):
        return f"<BasketballTeamGameStats {self.team_name} match_id={self.match_id} l5={self.l5_wins}W-{self.l5_losses}L>"


class BasketballPredictionLog(Base):
    __tablename__ = 'basketball_prediction_log'

    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, ForeignKey('basketball_matches.id'), nullable=False, index=True)
    prediction_date = Column(Date, nullable=False, index=True)
    bet_type = Column(String(50), nullable=False)
    pick = Column(String(50), nullable=False)
    confidence = Column(Float)
    tested_accuracy = Column(Float)
    sample_size = Column(Integer)
    odds = Column(Float)
    model_prob = Column(Float)
    bookmaker_prob = Column(Float)
    value_edge = Column(Float)
    is_value = Column(Integer, default=0)
    profit = Column(Float)
    reasons = Column(Text)  # JSON string
    status = Column(String(20), default='pending')  # pending, correct, incorrect, void
    result = Column(String(50))
    created_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime)

    __table_args__ = (
        UniqueConstraint('match_id', 'bet_type', 'prediction_date', name='uq_bball_prediction_log'),
        Index('ix_bball_pred_log_status_date', 'status', 'prediction_date'),
    )

    match = relationship("BasketballMatch", backref="predictions")

    def __repr__(self):
        return f"<BasketballPredictionLog {self.bet_type}: {self.pick} ({self.status})>"


class AmericanFootballMatch(Base):
    __tablename__ = 'american_football_matches'

    id = Column(Integer, primary_key=True, autoincrement=True)
    external_id = Column(String(100), unique=True, nullable=False, index=True)
    league = Column(String(50), nullable=False, index=True)
    league_api_id = Column(Integer, index=True)
    season = Column(String(20), nullable=False, index=True)
    season_type = Column(String(20))  # REG, WC, DIV, CON, SB
    week = Column(Integer, index=True)
    match_date = Column(Date, nullable=False, index=True)
    match_time = Column(String(10))          # Kickoff time in Nigeria WAT (HH:MM)
    kickoff_utc = Column(DateTime)           # Exact UTC kickoff datetime for pre-kickoff checks
    fixture_status = Column(String(20))      # e.g. NS, 1H, HT, 2H, FT, AET, PEN, PST
    home_team = Column(String(100), nullable=False)
    away_team = Column(String(100), nullable=False)
    home_team_api_id = Column(Integer, index=True)
    away_team_api_id = Column(Integer, index=True)

    home_score = Column(Integer)
    away_score = Column(Integer)
    result = Column(String(1))  # H, A, or T (tie)

    home_rest_days = Column(Integer)
    away_rest_days = Column(Integer)

    # Team box score stats - Home
    home_total_yards = Column(Integer)
    home_passing_yards = Column(Integer)
    home_rushing_yards = Column(Integer)
    home_turnovers = Column(Integer)
    home_sacks = Column(Integer)           # defensive sacks made
    home_sacks_allowed = Column(Integer)   # offensive sacks suffered
    home_penalties = Column(Integer)
    home_penalty_yards = Column(Integer)
    home_first_downs = Column(Integer)

    # Team box score stats - Away
    away_total_yards = Column(Integer)
    away_passing_yards = Column(Integer)
    away_rushing_yards = Column(Integer)
    away_turnovers = Column(Integer)
    away_sacks = Column(Integer)
    away_sacks_allowed = Column(Integer)
    away_penalties = Column(Integer)
    away_penalty_yards = Column(Integer)
    away_first_downs = Column(Integer)

    # Lines / odds for later stages
    home_odds = Column(Float)
    away_odds = Column(Float)
    spread_line = Column(Float)
    total_line = Column(Float)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint('external_id', name='uq_nfl_match_external_id'),
        Index('ix_nfl_match_date_teams', 'match_date', 'home_team', 'away_team'),
    )

    def __repr__(self):
        return f"<AmericanFootballMatch {self.home_team} vs {self.away_team} ({self.season} W{self.week})>"


class AmericanFootballTeamGameStats(Base):
    __tablename__ = 'american_football_team_game_stats'

    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, ForeignKey('american_football_matches.id'), nullable=False, index=True)
    team_name = Column(String(100), nullable=False, index=True)
    is_home = Column(Integer, nullable=False)  # 1 for home, 0 for away

    # Last 3 games (strictly same season, earlier games only)
    l3_pts_for = Column(Float)
    l3_pts_against = Column(Float)
    l3_total_yards = Column(Float)
    l3_passing_yards = Column(Float)
    l3_rushing_yards = Column(Float)
    l3_turnovers = Column(Float)
    l3_sacks = Column(Float)
    l3_penalties = Column(Float)
    l3_wins = Column(Integer)
    l3_losses = Column(Integer)
    l3_ties = Column(Integer)

    # Last 5 games (strictly same season, earlier games only)
    l5_pts_for = Column(Float)
    l5_pts_against = Column(Float)
    l5_total_yards = Column(Float)
    l5_passing_yards = Column(Float)
    l5_rushing_yards = Column(Float)
    l5_turnovers = Column(Float)
    l5_sacks = Column(Float)
    l5_penalties = Column(Float)
    l5_wins = Column(Integer)
    l5_losses = Column(Integer)
    l5_ties = Column(Integer)

    # Season so far (strictly same season, earlier games only)
    season_pts_for = Column(Float)
    season_pts_against = Column(Float)
    season_total_yards = Column(Float)
    season_passing_yards = Column(Float)
    season_rushing_yards = Column(Float)
    season_turnovers = Column(Float)
    season_sacks = Column(Float)
    season_penalties = Column(Float)
    season_wins = Column(Integer)
    season_losses = Column(Integer)
    season_ties = Column(Integer)

    # Home / Away records (strictly same season so far)
    home_season_wins = Column(Integer)
    home_season_losses = Column(Integer)
    home_season_ties = Column(Integer)
    home_season_pts_for = Column(Float)
    home_season_pts_against = Column(Float)

    away_season_wins = Column(Integer)
    away_season_losses = Column(Integer)
    away_season_ties = Column(Integer)
    away_season_pts_for = Column(Float)
    away_season_pts_against = Column(Float)

    # Previous season summary kept separate (never mixed into current-season L3/L5/Season stats)
    prev_season_wins = Column(Integer)
    prev_season_losses = Column(Integer)
    prev_season_ties = Column(Integer)
    prev_season_pts_for = Column(Float)
    prev_season_pts_against = Column(Float)
    carries_prior_season = Column(Integer, default=0)  # 0 = strictly same-season stats

    # Rest & data sufficiency
    rest_days = Column(Integer)
    prior_season_games_count = Column(Integer, default=0)
    has_enough_data_l3 = Column(Integer, default=0)  # 1 if >= 3 same-season prior games
    has_enough_data_l5 = Column(Integer, default=0)  # 1 if >= 5 same-season prior games

    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint('match_id', 'team_name', name='uq_nfl_team_game_stats'),
        Index('ix_nfl_team_stats_team_match', 'team_name', 'match_id'),
    )

    match = relationship("AmericanFootballMatch", backref="team_stats")

    def __repr__(self):
        return (
            f"<AmericanFootballTeamGameStats {self.team_name} match_id={self.match_id} "
            f"season={self.season_wins}W-{self.season_losses}L>"
        )


class AmericanFootballPredictionLog(Base):
    __tablename__ = 'american_football_prediction_log'

    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, ForeignKey('american_football_matches.id'), nullable=False, index=True)
    prediction_date = Column(Date, nullable=False, index=True)
    bet_type = Column(String(50), nullable=False)
    pick = Column(String(50), nullable=False)
    confidence = Column(Float)
    tested_accuracy = Column(Float)
    sample_size = Column(Integer)
    odds = Column(Float)
    model_prob = Column(Float)
    bookmaker_prob = Column(Float)
    value_edge = Column(Float)
    is_value = Column(Integer, default=0)
    profit = Column(Float)
    reasons = Column(Text)  # JSON string
    status = Column(String(20), default='pending')  # pending, correct, incorrect, void
    result = Column(String(50))
    created_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime)

    __table_args__ = (
        UniqueConstraint('match_id', 'bet_type', 'prediction_date', name='uq_nfl_prediction_log'),
        Index('ix_nfl_pred_log_status_date', 'status', 'prediction_date'),
    )

    match = relationship("AmericanFootballMatch", backref="predictions")

    def __repr__(self):
        return f"<AmericanFootballPredictionLog {self.bet_type}: {self.pick} ({self.status})>"


class PlayerInjury(Base):
    """Tracks player injuries that can affect a team's upcoming match.

    Kept strictly historical for backtesting: an injury only counts for a match
    if it was reported on or before the match date and the player had not yet
    returned (expected_return_date is NULL or on/after the match date).
    """

    __tablename__ = 'player_injuries'

    id = Column(Integer, primary_key=True, autoincrement=True)
    sport = Column(String(30), nullable=False, index=True)  # football, basketball, american_football
    team_name = Column(String(100), nullable=False, index=True)
    player_name = Column(String(100), nullable=False)
    position = Column(String(40))  # e.g. QB, PG, ST
    injury = Column(String(120))   # e.g. hamstring, ACL, concussion
    status = Column(String(20), nullable=False)  # out, doubtful, questionable
    reported_date = Column(Date, nullable=False, index=True)
    expected_return_date = Column(Date)
    source = Column(String(60))  # e.g. csv, api, manual
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        Index('ix_player_injuries_sport_team_date', 'sport', 'team_name', 'reported_date'),
    )

    def __repr__(self):
        return f"<PlayerInjury {self.player_name} {self.team_name} {self.sport} {self.status}>"


class IceHockeyMatch(Base):
    __tablename__ = 'ice_hockey_matches'

    id = Column(Integer, primary_key=True, autoincrement=True)
    external_id = Column(String(100), unique=True, nullable=False, index=True)
    league = Column(String(50), nullable=False, index=True)
    league_api_id = Column(Integer, index=True)
    season = Column(String(20), nullable=False, index=True)
    match_date = Column(Date, nullable=False, index=True)
    match_time = Column(String(10))          # Kickoff time in Nigeria WAT (HH:MM)
    kickoff_utc = Column(DateTime)           # Exact UTC kickoff datetime for pre-kickoff checks
    fixture_status = Column(String(20))      # e.g. NS, P1, P2, P3, OT, FT, AOT, AP
    home_team = Column(String(100), nullable=False)
    away_team = Column(String(100), nullable=False)
    home_team_api_id = Column(Integer, index=True)
    away_team_api_id = Column(Integer, index=True)

    home_score = Column(Integer)             # Final score (incl. OT/SO)
    away_score = Column(Integer)
    home_reg_score = Column(Integer)         # 60-minute regulation score
    away_reg_score = Column(Integer)
    ended_in = Column(String(10))            # REG, OT, or SO
    home_p1 = Column(Integer)
    home_p2 = Column(Integer)
    home_p3 = Column(Integer)
    home_ot_goals = Column(Integer)
    away_p1 = Column(Integer)
    away_p2 = Column(Integer)
    away_p3 = Column(Integer)
    away_ot_goals = Column(Integer)
    result = Column(String(1))               # H or A (NHL has no ties)

    home_rest_days = Column(Integer)
    away_rest_days = Column(Integer)

    # Team box score stats
    home_shots = Column(Integer)
    away_shots = Column(Integer)
    home_pp_goals = Column(Integer)
    away_pp_goals = Column(Integer)
    home_pp_opportunities = Column(Integer)
    away_pp_opportunities = Column(Integer)
    home_pim = Column(Integer)
    away_pim = Column(Integer)
    home_faceoff_wins = Column(Integer)
    away_faceoff_wins = Column(Integer)
    home_hits = Column(Integer)
    away_hits = Column(Integer)
    home_giveaways = Column(Integer)
    away_giveaways = Column(Integer)
    home_takeaways = Column(Integer)
    away_takeaways = Column(Integer)

    # Starting goalies & saves (where available)
    home_goalie = Column(String(100))
    away_goalie = Column(String(100))
    home_goalie_saves = Column(Integer)
    away_goalie_saves = Column(Integer)

    # Lines / odds
    home_odds = Column(Float)
    away_odds = Column(Float)
    puck_line = Column(Float, default=-1.5)
    total_line = Column(Float, default=5.5)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint('external_id', name='uq_nhl_match_external_id'),
        Index('ix_nhl_match_date_teams', 'match_date', 'home_team', 'away_team'),
    )

    def __repr__(self):
        return f"<IceHockeyMatch {self.home_team} vs {self.away_team} ({self.match_date})>"


class IceHockeyTeamGameStats(Base):
    """Pre-game rolling team stats calculated strictly from EARLIER games."""
    __tablename__ = 'ice_hockey_team_game_stats'

    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, ForeignKey('ice_hockey_matches.id'), nullable=False, index=True)
    team = Column(String(100), nullable=False, index=True)
    is_home = Column(Integer, nullable=False)

    games_played_prior = Column(Integer, default=0)
    sufficient_data = Column(Integer, default=0)
    rest_days = Column(Integer)

    l5_goals_for = Column(Float)
    l5_goals_against = Column(Float)
    l5_shots_for = Column(Float)
    l5_shots_against = Column(Float)
    l5_pp_goals = Column(Float)
    l5_win_pct = Column(Float)

    l10_goals_for = Column(Float)
    l10_goals_against = Column(Float)
    l10_shots_for = Column(Float)
    l10_win_pct = Column(Float)

    venue_win_pct = Column(Float)
    venue_goals_for = Column(Float)
    venue_goals_against = Column(Float)

    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint('match_id', 'team', name='uq_nhl_team_game_stats'),
    )


class IceHockeyPredictionLog(Base):
    __tablename__ = 'ice_hockey_prediction_log'

    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, ForeignKey('ice_hockey_matches.id'), nullable=False, index=True)
    prediction_date = Column(Date, nullable=False, index=True)
    bet_type = Column(String(50), nullable=False)
    pick = Column(String(50), nullable=False)
    confidence = Column(Float)
    tested_accuracy = Column(Float)
    sample_size = Column(Integer)
    odds = Column(Float)
    model_prob = Column(Float)
    bookmaker_prob = Column(Float)
    value_edge = Column(Float)
    is_value = Column(Integer, default=0)
    profit = Column(Float)
    reasons = Column(Text)
    status = Column(String(20), default='pending')
    result = Column(String(50))
    created_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime)

    __table_args__ = (
        UniqueConstraint('match_id', 'bet_type', 'prediction_date', name='uq_nhl_prediction_log'),
        Index('ix_nhl_pred_log_status_date', 'status', 'prediction_date'),
    )

    match = relationship("IceHockeyMatch", backref="predictions")


class LeagueRegistry(Base):
    """Tracks every discovered football league/cup, its coverage, status, and API request cost."""

    __tablename__ = 'league_registry'

    id = Column(Integer, primary_key=True, autoincrement=True)
    api_id = Column(Integer, unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False, index=True)
    country = Column(String(80), nullable=False, default="", index=True)
    country_code = Column(String(12), default="")
    region = Column(String(40), default="World", index=True)
    league_type = Column(String(20), default="League")
    current_season = Column(Integer)
    coverage_tier = Column(String(20), default="scores_only")  # full_stats | scores_only | minimal
    has_fixtures = Column(Integer, default=1)
    has_events = Column(Integer, default=0)
    has_lineups = Column(Integer, default=0)
    has_stats = Column(Integer, default=0)
    has_odds = Column(Integer, default=0)
    has_standings = Column(Integer, default=0)
    status = Column(String(20), default="Pending", index=True)  # Active | Scores only | Pending | Disabled
    is_excluded_category = Column(Integer, default=0)  # 1 = youth/reserve/amateur/women
    priority = Column(Integer, default=3, index=True)
    division_tier = Column(Integer, default=1, index=True)
    competition_type = Column(String(20), default="league", index=True)  # league | cup | continental | international
    csv_code = Column(String(16))
    seasons_imported = Column(Text, default="[]")
    matches_saved = Column(Integer, default=0)
    request_cost = Column(Integer, default=0)
    search_count = Column(Integer, default=0)
    open_count = Column(Integer, default=0)
    fav_count = Column(Integer, default=0)
    manual_priority = Column(Integer, default=0)
    last_updated = Column(DateTime)


class OddsSnapshot(Base):
    """Timestamped odds snapshot per game, provider, bookmaker, and market."""

    __tablename__ = 'odds_snapshots'

    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, ForeignKey('matches.id'), nullable=False, index=True)
    external_id = Column(String(64), index=True)
    provider = Column(String(40), nullable=False, default="api-football")
    bookmaker = Column(String(60), nullable=False, default="preferred")
    market = Column(String(40), nullable=False, index=True)
    odds_json = Column(Text, nullable=False)
    fetched_at = Column(DateTime, nullable=False, index=True)
    snapshot_date = Column(Date, index=True)
    is_opening = Column(Integer, default=0, index=True)
    is_closing = Column(Integer, default=0, index=True)

    __table_args__ = (
        UniqueConstraint(
            'match_id', 'provider', 'bookmaker', 'market', 'fetched_at',
            name='uq_odds_snap_key',
        ),
    )


class TeamRegistry(Base):
    """Permanent API-Football team registry keyed by api_team_id so same-name clubs never merge."""

    __tablename__ = 'team_registry'

    id = Column(Integer, primary_key=True, autoincrement=True)
    api_team_id = Column(Integer, unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False, index=True)
    country = Column(String(80), nullable=False, default="", index=True)
    last_league_api_id = Column(Integer)
    last_seen_at = Column(DateTime, default=datetime.utcnow)


def ensure_schema(engine):
    """Add any new columns to existing SQLite tables without losing data."""
    expected_columns = {
        "matches": {
            "league_api_id": "INTEGER",
            "stage": "VARCHAR(40)",
            "leg": "INTEGER",
            "kickoff_utc": "DATETIME",
            "fixture_status": "VARCHAR(20)",
            "home_team_api_id": "INTEGER",
            "away_team_api_id": "INTEGER",
            "dc_1x_odds": "FLOAT",
            "dc_x2_odds": "FLOAT",
            "dc_12_odds": "FLOAT",
            "over_25_odds": "FLOAT",
            "under_25_odds": "FLOAT",
            "btts_yes_odds": "FLOAT",
            "btts_no_odds": "FLOAT",
            "odds_updated_at": "DATETIME",
        },
        "team_match_stats": {
            "days_rest": "INTEGER",
        },
        "prediction_log": {
            "odds": "FLOAT",
            "model_prob": "FLOAT",
            "bookmaker_prob": "FLOAT",
            "value_edge": "FLOAT",
            "is_value": "INTEGER DEFAULT 0",
            "profit": "FLOAT",
            "model_version": "VARCHAR(40)",
            "odds_snapshot_json": "TEXT",
        },
        "basketball_matches": {
            "league_api_id": "INTEGER",
            "season_type": "VARCHAR(30)",
            "home_ot": "INTEGER",
            "away_ot": "INTEGER",
            "kickoff_utc": "DATETIME",
            "fixture_status": "VARCHAR(20)",
            "home_team_api_id": "INTEGER",
            "away_team_api_id": "INTEGER",
        },
        "american_football_matches": {
            "league_api_id": "INTEGER",
            "kickoff_utc": "DATETIME",
            "fixture_status": "VARCHAR(20)",
            "home_team_api_id": "INTEGER",
            "away_team_api_id": "INTEGER",
        },
        "basketball_prediction_log": {
            "odds": "FLOAT",
            "model_prob": "FLOAT",
            "bookmaker_prob": "FLOAT",
            "value_edge": "FLOAT",
            "is_value": "INTEGER DEFAULT 0",
            "profit": "FLOAT",
            "model_version": "VARCHAR(40)",
            "odds_snapshot_json": "TEXT",
        },
        "american_football_prediction_log": {
            "odds": "FLOAT",
            "model_prob": "FLOAT",
            "bookmaker_prob": "FLOAT",
            "value_edge": "FLOAT",
            "is_value": "INTEGER DEFAULT 0",
            "profit": "FLOAT",
            "model_version": "VARCHAR(40)",
            "odds_snapshot_json": "TEXT",
        },
        "league_registry": {
            "division_tier": "INTEGER DEFAULT 1",
            "competition_type": "VARCHAR(20) DEFAULT 'league'",
            "search_count": "INTEGER DEFAULT 0",
            "open_count": "INTEGER DEFAULT 0",
            "fav_count": "INTEGER DEFAULT 0",
            "manual_priority": "INTEGER DEFAULT 0",
        },
        "ice_hockey_matches": {
            "league_api_id": "INTEGER",
            "home_team_api_id": "INTEGER",
            "away_team_api_id": "INTEGER",
            "ended_in": "VARCHAR(10)",
            "home_p1": "INTEGER",
            "home_p2": "INTEGER",
            "home_p3": "INTEGER",
            "home_ot_goals": "INTEGER",
            "away_p1": "INTEGER",
            "away_p2": "INTEGER",
            "away_p3": "INTEGER",
            "away_ot_goals": "INTEGER",
            "home_pp_opportunities": "INTEGER",
            "away_pp_opportunities": "INTEGER",
            "home_faceoff_wins": "INTEGER",
            "away_faceoff_wins": "INTEGER",
            "home_hits": "INTEGER",
            "away_hits": "INTEGER",
            "home_giveaways": "INTEGER",
            "away_giveaways": "INTEGER",
            "home_takeaways": "INTEGER",
            "away_takeaways": "INTEGER",
            "home_goalie": "VARCHAR(100)",
            "away_goalie": "VARCHAR(100)",
            "home_goalie_saves": "INTEGER",
            "away_goalie_saves": "INTEGER",
        },
    }
    with engine.begin() as conn:
        for table, columns in expected_columns.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            for col_name, col_type in columns.items():
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"))


_ENSURED_SCHEMA_PATHS = {}


def get_engine(db_path: str = None):
    if db_path is None:
        db_path = os.path.join(Path(__file__).parent.parent.parent, 'data', 'matches.db')
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    return create_engine(f'sqlite:///{db_path}', echo=False)


def _needs_schema_check(db_path: str = None) -> bool:
    resolved = db_path or os.path.join(Path(__file__).parent.parent.parent, 'data', 'matches.db')
    abs_p = os.path.abspath(resolved)
    if not os.path.exists(abs_p):
        _ENSURED_SCHEMA_PATHS.pop(abs_p, None)
        return True
    try:
        stat = os.stat(abs_p)
    except OSError:
        return True
    if stat.st_size == 0:
        _ENSURED_SCHEMA_PATHS.pop(abs_p, None)
        return True
    return _ENSURED_SCHEMA_PATHS.get(abs_p) != stat.st_ino


def _mark_schema_ensured(db_path: str = None):
    resolved = db_path or os.path.join(Path(__file__).parent.parent.parent, 'data', 'matches.db')
    abs_p = os.path.abspath(resolved)
    if os.path.exists(abs_p):
        try:
            _ENSURED_SCHEMA_PATHS[abs_p] = os.stat(abs_p).st_ino
        except OSError:
            pass


def get_session(db_path: str = None):
    engine = get_engine(db_path)
    if _needs_schema_check(db_path):
        Base.metadata.create_all(engine)
        ensure_schema(engine)
        _mark_schema_ensured(db_path)
    Session = sessionmaker(bind=engine)
    return Session()


def init_db(db_path: str = None):
    engine = get_engine(db_path)
    Base.metadata.create_all(engine)
    ensure_schema(engine)
    _mark_schema_ensured(db_path)
    return engine