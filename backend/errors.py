"""Error text: what the user may see, and what may be written to the log.

Exceptions from `requests` contain the full request URL, and the Google and Meta
APIs take keys and tokens as URL parameters. So raw exception text never goes to
the browser, and secrets are blanked out before anything is logged.
"""
import re, sys, traceback

import requests

_SECRET_PARAM = re.compile(
    r"\b(key|client_secret|access_token|refresh_token|fb_exchange_token|code)=[^&\s'\"]+")


class SetupError(RuntimeError):
    """Something the person running the app has to fix. Safe to show as is."""


def redact(text):
    return _SECRET_PARAM.sub(r"\1=[hidden]", text)


def log_exception():
    print(redact(traceback.format_exc()), file=sys.stderr)


def public_message(exc):
    if isinstance(exc, SetupError):
        return str(exc)
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"An external service answered with HTTP {exc.response.status_code}. Details are in the server log."
    return "Something went wrong. Details are in the server log."
