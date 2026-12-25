class TmsError(Exception):
    """Base class. Messages never contain keys, bodies or customer data."""


class TmsUnavailable(TmsError):
    """Retries ran out. For a write, the result is unknown: it may have been saved."""


class TmsRejected(TmsError):
    """A definite 4xx. Nothing was written."""

    def __init__(self, status: int, code: str):
        super().__init__(f"{status} {code}")
        self.status, self.code = status, code


class TmsNotFound(TmsRejected):
    pass


class TmsUnauthorized(TmsRejected):
    pass
