"""Classify quota exhaustion vs temporary throttling without logging secrets."""
import json
import math
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


def retry_delay(exc, attempt):
    """None means intervention is needed; otherwise seconds before retrying."""
    status=getattr(exc,'status_code',None) or getattr(exc,'code',None)
    if status!=429:return None
    details=getattr(exc,'details',{})
    body=getattr(exc,'body',{})
    text=(str(exc)+' '+json.dumps(details,default=str)+' '+json.dumps(body,default=str)).lower()
    compact=re.sub(r'[^a-z0-9]','',text)
    if (any(word in compact for word in ('insufficientquota','billinghardlimit','billingdisabled',
                                         'perday','dailyquota','credits exhausted'.replace(' ','')))
            or re.search(r'(?:limit|quotavalue)["\s:]+0(?:\D|$)',text)):
        return None
    headers=getattr(getattr(exc,'response',None),'headers',{}) or {}
    value=headers.get('retry-after') or headers.get('Retry-After')
    delay=None
    if value is not None:
        try:delay=float(value)
        except (ValueError,TypeError):
            try:delay=(parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()
            except (ValueError,TypeError,OverflowError):pass
    if delay is None:
        match=re.search(r'retrydelay["\s:]+([0-9.]+)s',text)
        if match:
            try:delay=float(match[1])
            except ValueError:pass
    if delay is None or not math.isfinite(delay):delay=min(300,30*2**attempt)
    return max(1,math.ceil(delay))
