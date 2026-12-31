"""No test may reach a real mail server: repeated bad sign-ins can get an address blocked."""

import smtplib

import pytest


@pytest.fixture(autouse=True)
def no_real_mail(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a real mail connection")

    monkeypatch.setattr(smtplib, "SMTP", refuse)
