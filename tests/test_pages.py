import re

import pytest

TEACHER_PAGES = ["/teacher", "/teacher/materials", "/teacher/tasks/new", "/teacher/tasks/1",
                 "/teacher/tasks/1/edit", "/teacher/tasks/1/students/2", "/teacher/tasks/1/scores"]
STUDENT_PAGES = ["/student", "/student/tasks/1", "/student/tasks/1/materials/1",
                 "/student/tasks/1/teach", "/student/tasks/1/results"]


def test_login_page(client):
    client.cookies.clear()
    assert client.get("/login").status_code == 200
    r = client.get("/teacher", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login?next=")


@pytest.mark.parametrize("path", TEACHER_PAGES)
def test_teacher_pages(as_user, path):
    r = as_user("t001").get(path)
    assert r.status_code == 200 and "王老師" in r.text
    script = re.search(r'src="(/static/js/pages/[^"]+)"', r.text).group(1)
    assert as_user("t001").get(script).status_code == 200


@pytest.mark.parametrize("path", STUDENT_PAGES)
def test_student_pages(as_user, path):
    r = as_user("s001").get(path)
    assert r.status_code == 200
    script = re.search(r'src="(/static/js/pages/[^"]+)"', r.text).group(1)
    assert as_user("s001").get(script).status_code == 200


def test_wrong_role_redirects_home(as_user):
    r = as_user("s001").get("/teacher", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/student"
