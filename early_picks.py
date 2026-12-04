"""Early picks: games up to AHEAD_DAYS ahead get a provisional pick (pipeline.forecast_ahead), shown on the Games page.

Shared by the pipeline (how far ahead to predict) and the site (the date picker's last day), so the calendar and the
picks can never disagree. Kept free of imports so the web app and the pipeline can both load it."""

AHEAD_DAYS = 7
EARLY_PICK_TIP = ("Made days ahead from today's data; updated each morning and final at noon ET on game day.")
