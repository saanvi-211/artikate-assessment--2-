"""
Thin wrapper around whatever the actual third-party email API is. Not
implemented for real here since the brief doesn't name a specific provider -
tests mock this class directly. In a real project this is where the
SendGrid/SES/Postmark SDK call would live, plus mapping their specific
exceptions/status codes onto EmailProviderError.
"""


class EmailProviderError(Exception):
    pass


class EmailProviderClient:
    def send(self, to_address: str, template: str, context: dict) -> None:
        raise NotImplementedError("wire up the real provider SDK here")
