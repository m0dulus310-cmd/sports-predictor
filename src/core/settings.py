from typing import Optional
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path


ENV_PATH = Path(__file__).parent.parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_PATH,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # Football (Soccer) Data APIs
    FOOTBALL_API_KEY: str = Field(
        default="your_pitchapi_key_here",
        description="API key for API-Football (https://api-football.com) - free tier: 10 req/min"
    )
    
    # Future sports API keys (placeholders)
    BASKETBALL_API_KEY: str = Field(
        default="your_basketball_api_key_here",
        description="API key for basketball data (e.g., SportRadar, BallDontLie, etc.)"
    )
    
    AMERICAN_FOOTBALL_API_KEY: str = Field(
        default="your_nfl_api_key_here",
        description="API key for American football data (e.g., SportRadar, MySportsFeeds, etc.)"
    )
    
    # Odds provider API key
    ODDS_API_KEY: str = Field(
        default="your_odds_api_key_here",
        description="API key for betting odds (e.g., The Odds API, Pinnacle, etc.)"
    )
    
    # Database
    DATABASE_URL: str = Field(
        default="sqlite:///data/matches.db",
        description="SQLAlchemy database URL"
    )
    
    # Logging
    LOG_LEVEL: str = Field(
        default="INFO",
        description="Logging level (DEBUG, INFO, WARNING, ERROR)"
    )
    
    def get_football_api_key(self) -> str:
        key = self.FOOTBALL_API_KEY
        if not key or key == "your_pitchapi_key_here":
            raise ValueError(
                f"FOOTBALL_API_KEY is not set or still has placeholder value. "
                f"Expected .env at: {ENV_PATH.resolve()}. "
                f"Get a free key at https://api-football.com and add it to your .env file."
            )
        return key
    
    def get_basketball_api_key(self) -> str:
        key = self.BASKETBALL_API_KEY
        if not key or key == "your_basketball_api_key_here":
            # API-Sports shares the same API key across sports if BASKETBALL_API_KEY isn't set separately
            try:
                return self.get_football_api_key()
            except ValueError:
                raise ValueError(
                    "BASKETBALL_API_KEY is not set. "
                    "Add BASKETBALL_API_KEY (or your API-Sports FOOTBALL_API_KEY) to your .env file."
                )
        return key
    
    def get_american_football_api_key(self) -> str:
        key = self.AMERICAN_FOOTBALL_API_KEY
        if not key or key == "your_nfl_api_key_here":
            # API-Sports shares the same API key across sports if AMERICAN_FOOTBALL_API_KEY isn't set separately
            try:
                return self.get_football_api_key()
            except ValueError:
                raise ValueError(
                    "AMERICAN_FOOTBALL_API_KEY is not set. "
                    "Add AMERICAN_FOOTBALL_API_KEY (or your API-Sports FOOTBALL_API_KEY) to your .env file."
                )
        return key
    
    def get_odds_api_key(self) -> str:
        key = self.ODDS_API_KEY
        if not key or key == "your_odds_api_key_here":
            raise ValueError(
                "ODDS_API_KEY is not set. "
                "Get a key from your odds provider and add it to your .env file."
            )
        return key


_settings_instance: Optional[Settings] = None


def get_settings() -> Settings:
    global _settings_instance
    if _settings_instance is None:
        _settings_instance = Settings()
    return _settings_instance


def reload_settings() -> Settings:
    global _settings_instance
    _settings_instance = Settings()
    return _settings_instance