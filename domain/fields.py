"""Validated recording-clock and property vocabulary."""
from datetime import datetime, timezone
import re

from runtime.errors import BusinessError

BOATS = ("kayak","canoe","dinghy")
CAPABILITIES = ("handrail","parking","low-step","public-access","dolly-path")


def fail(message,code="invalid_input",status=400):
    raise BusinessError(message,status,code=code)


def text(body,key,low=1,high=180):
    raw = body.get(key)
    if not isinstance(raw,str) or not low<=len(raw.strip())<=high or any(ord(char)<32 for char in raw):
        fail(f"{key} needs {low}–{high} printable characters")
    return raw.strip()


def code(body,key):
    raw = text(body,key,high=38)
    if not re.fullmatch(r"[A-Z][A-Z0-9-]+",raw):
        fail(f"{key} must use an uppercase ramp or source identifier")
    return raw


def integer(body,key,minimum,maximum):
    raw = body.get(key)
    if type(raw) is not int or not minimum<=raw<=maximum:
        fail(f"{key} must be an integer in {minimum}–{maximum}")
    return raw


def choice(body,key,options):
    raw = text(body,key)
    if raw not in options:
        fail(f"{key} must be one of {', '.join(options)}")
    return raw


def choices(body,key,options,*,allow_empty=False):
    raw = body.get(key)
    if not isinstance(raw,list) or len(raw)>len(options) or (not allow_empty and not raw):
        fail(f"{key} needs a list drawn from {', '.join(options)}")
    if not all(isinstance(value,str) and value in options for value in raw) or len(set(raw))!=len(raw):
        fail(f"{key} includes an unknown or duplicate option")
    return tuple(sorted(raw))


def clock(body,key):
    raw = text(body,key,low=20,high=20)
    try:
        instant = datetime.strptime(raw,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        fail(f"{key} must use UTC YYYY-MM-DDTHH:MM:SSZ")
    if not 2000<=instant.year<=2099 or stamp(instant.timestamp())!=raw:
        fail(f"{key} must be a UTC timestamp between years 2000 and 2099")
    return int(instant.timestamp())


def stamp(value):
    return datetime.fromtimestamp(value,timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
