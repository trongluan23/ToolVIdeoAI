from types import SimpleNamespace as NS
import pytest
from providers.translation_retry import retry_delay


class Limited(Exception):
    status_code=429


@pytest.mark.parametrize('body',[{'error':{'code':'insufficient_quota'}},
    {'error':{'details':[{'violations':[{'quotaId':'GenerateRequestsPerDayPerProject'}]}]}},
    {'error':{'message':'Quota exceeded, limit: 0'}}])
def test_hard_quota_never_retries(body):
    exc=Limited();exc.body=body
    assert retry_delay(exc,0) is None


def test_retry_after_and_google_retry_delay():
    exc=Limited();exc.response=NS(headers={'Retry-After':'75'})
    assert retry_delay(exc,0)==75
    exc.response=None;exc.details={'error':{'details':[{'retryDelay':'12.3s'}]}}
    assert retry_delay(exc,0)==13


def test_unknown_429_has_bounded_backoff():
    assert retry_delay(Limited(),0)==30
    assert retry_delay(Limited(),7)==300
