"""Send sign-in links through a server-configured SMTP submission service."""

import smtplib
import ssl
from dataclasses import dataclass, field
from email.headerregistry import Address
from email.message import EmailMessage


@dataclass(frozen=True)
class SmtpEmailSender:
    host: str
    port: int
    sender: str
    username: str
    password: str = field(repr=False)

    def send_sign_in_link(self, email: str, redemption_url: str) -> None:
        message = EmailMessage()
        message["From"] = Address(addr_spec=self.sender)
        message["To"] = Address(addr_spec=email)
        message["Subject"] = "Your Radbarg sign-in link"
        message.set_content(
            "Open this link to continue in Radbarg. It expires and can be used once.\n\n"
            f"{redemption_url}\n\nIf you did not request this email, you can ignore it."
        )
        with smtplib.SMTP_SSL(
            self.host, self.port, timeout=10, context=ssl.create_default_context()
        ) as connection:
            connection.login(self.username, self.password)
            connection.send_message(message)
