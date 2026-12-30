from fastapi.testclient import TestClient

from tests.api.conftest import an_email, sign_in, sign_out


def test_a_signed_in_user_can_see_who_they_are(client: TestClient) -> None:
    email = an_email()

    sign_in(client, email, name="Asha Rao")

    response = client.get("/api/me")
    assert response.status_code == 200
    assert response.json() == {"email": email, "name": "Asha Rao"}


def test_without_a_session_there_is_no_user(client: TestClient) -> None:
    assert client.get("/api/me").status_code == 401


def test_once_signed_out_there_is_no_user(client: TestClient) -> None:
    sign_in(client, an_email())

    sign_out(client)

    assert client.get("/api/me").status_code == 401


def test_signing_in_again_with_the_same_email_is_the_same_user(client: TestClient) -> None:
    email = an_email()
    sign_in(client, email.upper(), name="Asha")
    assert client.get("/api/me").status_code == 200
    sign_in(client, email, name="Asha Rao")

    assert client.get("/api/me").json() == {"email": email, "name": "Asha Rao"}
