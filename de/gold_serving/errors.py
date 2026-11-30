"""Safe wire errors; never serialize upstream exception messages."""


class ServingError(Exception):
    def __init__(self, status, code, message, *, retryable=False, details=None):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.retryable, self.details = retryable, details or {}

    def body(self, request_id):
        return dict(status=self.status, data=None, message=self.message,
                    error=dict(code=self.code, requestId=request_id, retryable=self.retryable, details=self.details))


def physical_failure(error):
    """Classify typed driver/server failures without inspecting private text.

    clickhouse-connect wraps urllib3 timeouts in OperationalError with a cause.
    A connection refusal is also a ConnectTimeoutError subclass in urllib3,
    so it must remain unavailable rather than being mislabeled as a deadline.
    Server codes: ClickHouse src/Common/ErrorCodes.cpp (158,159,209).
    """
    from clickhouse_connect.driver.exceptions import ClickHouseError
    from urllib3.exceptions import ConnectTimeoutError,ReadTimeoutError,NewConnectionError
    pending=[error]
    seen=set()
    for _ in range(12):
        if not pending:
            break
        current=pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current,ClickHouseError):
            if getattr(current,'code',None) in (159,209) or getattr(current,'name',None) in ('TIMEOUT_EXCEEDED','SOCKET_TIMEOUT'):
                return ServingError(504,'QUERY_TIMEOUT','Gold query deadline exhausted.',retryable=True)
            if getattr(current,'code',None)==158 or getattr(current,'name',None)=='TOO_MANY_ROWS':
                return ServingError(422,'QUERY_BUDGET_EXCEEDED','Gold query exceeds a declared resource budget.')
        if isinstance(current,TimeoutError) or (isinstance(current,(ReadTimeoutError,ConnectTimeoutError))
                and not isinstance(current,NewConnectionError)):
            return ServingError(504,'QUERY_TIMEOUT','Gold query deadline exhausted.',retryable=True)
        for related in (getattr(current,'__cause__',None),getattr(current,'__context__',None),getattr(current,'reason',None)):
            if isinstance(related,BaseException):
                pending.append(related)
    return None
