"""
T0.2a: accuracy statistics, asserted on a throwaway database.

Replaces the old script-style test, which caught every exception and returned
True/False, so it could never fail (and read a non-existent attribute).
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'acc.db'}")
    database.Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


def add(db, home, away, confidence, predicted, actual=None):
    db.add(database.Prediction(
        home_team=home, away_team=away, game_date="2026-12-01", home_prob=60, away_prob=40,
        confidence=confidence, predicted_winner=predicted, actual_winner=actual,
        is_correct=None if actual is None else predicted == actual,
    ))
    db.commit()


def test_accuracy_counts_only_resolved_predictions(db):
    add(db, "New Jersey Devils", "San Jose Sharks", 8, "home", "home")    # correct, high confidence
    add(db, "Los Angeles Kings", "Vegas Golden Knights", 3, "away", "home")  # wrong, low confidence
    add(db, "Detroit Red Wings", "Calgary Flames", 6, "home")             # unresolved

    database.update_accuracy_stats(db)
    stats = database.get_or_create_overall_stats(db)

    assert (stats.total_predictions, stats.correct_predictions) == (2, 1)
    assert stats.accuracy_percentage == 50.0
    assert (stats.high_confidence_total, stats.high_confidence_correct) == (1, 1)
    assert (stats.low_confidence_total, stats.low_confidence_correct) == (1, 0)
    assert stats.medium_confidence_total == 0


def test_accuracy_is_zero_with_no_resolved_predictions(db):
    add(db, "New Jersey Devils", "San Jose Sharks", 7, "home")

    database.update_accuracy_stats(db)
    stats = database.get_or_create_overall_stats(db)

    assert (stats.total_predictions, stats.accuracy_percentage) == (0, 0)
