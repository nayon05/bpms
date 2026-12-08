from app.core.password_policy import password_problems


def test_policy() -> None:
    assert password_problems("short")
    assert password_problems("a" * 12)  # too repetitive
    assert password_problems("johnsmith-12345", "johnsmith@example.test")
    assert not password_problems("correct horse battery staple")
    assert password_problems("x" * 200)
