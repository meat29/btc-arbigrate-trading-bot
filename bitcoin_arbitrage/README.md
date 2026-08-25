Code of the monitor / trading bot is placed within the [`monitor/`](monitor) directory. Main class is [`monitor/monitor.py`](monitor/monitor.py). The current directory keeps mainly the flask app. Configuration is done via a [`settings.py` file](monitor/settings_sample.py).

The monitor gets started in a separate thread when the flask app starts. Paper trading is on by default; live trading stays off until you set `LIVE_TRADING=1` and `PAPER_TRADING=0`.

We use Gentella Admin for the templates.

Check out the GitHub repo for all the available widgets and components.
https://github.com/afourmy/flask-gentelella
