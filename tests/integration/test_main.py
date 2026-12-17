from __future__ import annotations

import json
import pathlib

import pytest

from coverage_comment import activities, main

DIFF_STDOUT = """diff --git a/foo.py b/foo.py
index 6c08c94..b65c612 100644
--- a/foo.py
+++ b/foo.py
@@ -6,0 +7,6 @@ if os.environ.get("B"):
+
+if os.environ.get("C"):
+    2
+
+if os.environ.get("D"):
+    3
"""


@pytest.fixture
def payload():
    RAW_DATA = {
        "meta": {
            "version": "0.0",
            "timestamp": "2021-12-26T22:27:40.683570",
            "branch_coverage": False,
            "show_contexts": False,
        },
        "files": {},
        "totals": {
            "covered_lines": 3,
            "num_statements": 10,
            "percent_covered": 30.0,
            "missing_lines": 7,
            "excluded_lines": 0,
            "num_branches": 0,
            "num_partial_branches": 0,
            "covered_branches": 0,
            "missing_branches": 0,
        },
    }
    return json.dumps({"coverage": 30.0, "raw_data": RAW_DATA, "coverage_path": "."})


def test_action__invalid_event_name(session, push_config, in_integration_env, get_logs):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )

    result = main.action(
        config=push_config(GITHUB_EVENT_NAME="pull_request_target"),
        github_session=session,
        http_session=session,
        git=None,
    )

    assert result == 1
    assert get_logs("ERROR", "This action's default behavior is to determine")


def test_action__explicit_activity(
    session, workflow_run_config, in_integration_env, get_logs, zip_bytes
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    session.register("GET", "/user", json={"login": "foo"})
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/actions/runs/123",
        json={
            "head_branch": "branch",
            "head_repository": {"owner": {"login": "bar/repo-name"}},
        },
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/pulls",
        match_params={
            "head": "bar/repo-name:branch",
            "sort": "updated",
            "direction": "desc",
            "state": "open",
        },
        json=[{"number": 456}],
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/actions/runs/123/artifacts",
        match_params={"page": "1"},
        json={
            "artifacts": [{"name": "python-coverage-comment-action", "id": 789}],
            "total_count": 1,
        },
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/actions/artifacts/789/zip",
        content=zip_bytes(
            filename="python-coverage-comment-action.txt", content="Hey!"
        ),
    )

    session.register("GET", "/repos/py-cov-action/foobar/issues/456/comments", json=[])

    session.register(
        "POST",
        "/repos/py-cov-action/foobar/issues/456/comments",
        json={"body": "Hey!"},
    )

    result = main.action(
        config=workflow_run_config(
            GITHUB_EVENT_NAME="something_else",
            ACTIVITY=activities.Activity.POST_COMMENT,
        ),
        github_session=session,
        http_session=session,
        git=None,
    )

    assert result == 0


def get_expected_output(
    comment_written: bool, reference_coverage: bool
) -> dict[str, str]:
    output = {
        "activity_run": '"process_pr"',
        "comment_file_written": str(comment_written).lower(),
        "new_covered_lines": "7",
        "new_num_statements": "9",
        "new_percent_covered": "0.7777777777777778",
        "new_missing_lines": "2",
        "new_excluded_lines": "0",
        "new_num_branches": "0",
        "new_num_partial_branches": "0",
        "new_covered_branches": "0",
        "new_missing_branches": "0",
        "diff_total_num_lines": "4",
        "diff_total_num_violations": "1",
        "diff_total_percent_covered": "0.75",
        "diff_num_changed_lines": "6",
    }
    if reference_coverage:
        output.update(
            {
                "reference_covered_lines": "3",
                "reference_num_statements": "10",
                "reference_percent_covered": "0.3",
                "reference_missing_lines": "7",
                "reference_excluded_lines": "0",
                "reference_num_branches": "0",
                "reference_num_partial_branches": "0",
                "reference_covered_branches": "0",
                "reference_missing_branches": "0",
            }
        )
    return output


def test_action__pull_request__store_comment(
    pull_request_config,
    session,
    in_integration_env,
    coverage_json,
    output_file,
    summary_file,
    capsys,
    git,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    # No existing badge in this test
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        status_code=404,
    )

    # Who am I
    session.register("GET", "/user", json={"login": "foo"})
    # Are there already comments
    session.register("GET", "/repos/py-cov-action/foobar/issues/2/comments", json=[])

    comment = None

    # Post a new comment
    session.register(
        "POST",
        "/repos/py-cov-action/foobar/issues/2/comments",
        status_code=403,
    )

    # What is the diff of the PR
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(
            GITHUB_OUTPUT=output_file, GITHUB_STEP_SUMMARY=summary_file
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    comment = json.loads(
        session.get_request(
            "POST", "/repos/py-cov-action/foobar/issues/2/comments"
        ).content.decode()
    )["body"]

    # Check that no annotations were made
    output = capsys.readouterr()
    assert output.err.strip() == ""

    comment_file = pathlib.Path("python-coverage-comment-action.txt").read_text()
    assert comment == comment_file
    assert comment == summary_file.read_text()

    s1 = "Coverage for the whole project is 77.77%. Previous coverage rate is not available"
    assert s1 in comment

    s2 = "In this PR, 4 new statements are added to the whole project, 3 of which are covered (75%)."
    assert s2 in comment

    s3 = "https://github.com/py-cov-action/foobar/pull/2/files#diff-b08fd7a517303ab07cfa211f74d03c1a4c2e64b3b0656d84ff32ecb449b785d2"
    assert s3 in comment

    s4 = "<!-- This comment was produced by python-coverage-comment-action -->"
    assert s4 in comment

    output = {
        key: value
        for key, value in (
            line.split("=") for line in output_file.read_text().strip().splitlines()
        )
    }
    assert output == get_expected_output(comment_written=True, reference_coverage=False)


@pytest.mark.add_branches("foo")
def test_action__pull_request__store_comment_not_targeting_default(
    pull_request_config,
    session,
    in_integration_env,
    output_file,
    summary_file,
    capsys,
    git,
    payload,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )

    # Who am I
    session.register("GET", "/user", json={"login": "foo"})
    # Are there already comments
    session.register("GET", "/repos/py-cov-action/foobar/issues/2/comments", json=[])

    # Post a new comment
    session.register(
        "POST",
        "/repos/py-cov-action/foobar/issues/2/comments",
        status_code=403,
    )

    # What is the diff of the PR
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(
            GITHUB_OUTPUT=output_file,
            GITHUB_STEP_SUMMARY=summary_file,
            GITHUB_BASE_REF="foo",
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    comment = json.loads(
        session.get_request(
            "POST", "/repos/py-cov-action/foobar/issues/2/comments"
        ).content.decode()
    )["body"]

    # Check that no annotations were made
    output = capsys.readouterr()
    assert output.err.strip() == ""

    comment_file = pathlib.Path("python-coverage-comment-action.txt").read_text()
    assert comment == comment_file
    assert comment == summary_file.read_text()
    assert (
        "Previous coverage rate is not available, cannot report on evolution."
        in comment
    )


def test_action__pull_request__post_comment(
    pull_request_config,
    session,
    in_integration_env,
    output_file,
    summary_file,
    git,
    payload,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )

    # There is an existing badge in this test, allowing to test the coverage evolution
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        text=payload,
        headers={"content-type": "application/vnd.github.raw+json"},
    )

    # Who am I
    session.register("GET", "/user", json={"login": "foo"})
    # Are there already comments
    session.register("GET", "/repos/py-cov-action/foobar/issues/2/comments", json=[])

    # What is the diff of the PR
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)

    comment = None

    # Post a new comment
    session.register(
        "POST",
        "/repos/py-cov-action/foobar/issues/2/comments",
        status_code=200,
    )

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(
            GITHUB_OUTPUT=output_file, GITHUB_STEP_SUMMARY=summary_file
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    comment = json.loads(
        session.get_request(
            "POST", "/repos/py-cov-action/foobar/issues/2/comments"
        ).content.decode()
    )["body"]

    assert not pathlib.Path("python-coverage-comment-action.txt").exists()
    assert "Coverage for the whole project went from 30% to 77.77%" in comment
    assert comment.count("<img") == 10
    assert comment == summary_file.read_text()

    output = {
        key: value
        for key, value in (
            line.split("=") for line in output_file.read_text().strip().splitlines()
        )
    }
    assert output == get_expected_output(comment_written=False, reference_coverage=True)


def test_action__push__non_default_branch(
    push_config,
    session,
    in_integration_env,
    output_file,
    summary_file,
    git,
    payload,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )

    # What is the diff of the `other` branch
    session.register(
        "GET", "/repos/py-cov-action/foobar/compare/main...other", text=DIFF_STDOUT
    )

    # There is an existing badge in this test, allowing to test the coverage evolution
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        text=payload,
        headers={"content-type": "application/vnd.github.raw+json"},
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/pulls",
        match_params={
            "state": "open",
            "head": "py-cov-action:other",
            "sort": "updated",
            "direction": "desc",
        },
        json=[{"number": 2}],
    )

    # Who am I
    session.register("GET", "/user", json={"login": "foo"})
    # Are there already comments
    session.register("GET", "/repos/py-cov-action/foobar/issues/2/comments", json=[])

    comment = None

    # Post a new comment
    session.register(
        "POST",
        "/repos/py-cov-action/foobar/issues/2/comments",
        status_code=200,
    )

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=push_config(
            GITHUB_REF="refs/heads/other",
            GITHUB_STEP_SUMMARY=summary_file,
            GITHUB_OUTPUT=output_file,
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    comment = json.loads(
        session.get_request(
            "POST", "/repos/py-cov-action/foobar/issues/2/comments"
        ).content.decode()
    )["body"]

    assert not pathlib.Path("python-coverage-comment-action.txt").exists()
    assert "Coverage for the whole project went from 30% to 77.77%" in comment
    assert comment == summary_file.read_text()

    output = {
        key: value
        for key, value in (
            line.split("=") for line in output_file.read_text().strip().splitlines()
        )
    }
    assert output == get_expected_output(comment_written=False, reference_coverage=True)


def test_action__push__no_branch(
    push_config,
    session,
    in_integration_env,
    git,
    get_logs,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )

    result = main.action(
        config=push_config(
            GITHUB_REF="refs/tags/v1.0.0",
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0
    assert get_logs("INFO", "This worflow is not triggered on a pull_request event")


def test_action__push__non_default_branch__no_pr(
    push_config,
    session,
    in_integration_env,
    output_file,
    summary_file,
    git,
    payload,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    # What is the diff of the `other` branch
    session.register(
        "GET", "/repos/py-cov-action/foobar/compare/main...other", text=DIFF_STDOUT
    )

    # There is an existing badge in this test, allowing to test the coverage evolution
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        text=payload,
        headers={"content-type": "application/vnd.github.raw+json"},
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/pulls",
        match_params={
            "state": "open",
            "head": "py-cov-action:other",
            "sort": "updated",
            "direction": "desc",
        },
        json=[],
    )
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/pulls",
        match_params={
            "state": "all",
            "head": "py-cov-action:other",
            "sort": "updated",
            "direction": "desc",
        },
        json=[],
    )

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=push_config(
            GITHUB_REF="refs/heads/other",
            GITHUB_STEP_SUMMARY=summary_file,
            GITHUB_OUTPUT=output_file,
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    assert pathlib.Path("python-coverage-comment-action.txt").exists()

    output = {
        key: value
        for key, value in (
            line.split("=") for line in output_file.read_text().strip().splitlines()
        )
    }
    assert output == get_expected_output(comment_written=True, reference_coverage=True)


def test_action__pull_request__force_store_comment(
    pull_request_config,
    session,
    in_integration_env,
    output_file,
    git,
    payload,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )

    # There is an existing badge in this test, allowing to test the coverage evolution
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        text=payload,
        headers={"content-type": "application/vnd.github.raw+json"},
    )

    # What is the diff of the PR
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(FORCE_WORKFLOW_RUN=True, GITHUB_OUTPUT=output_file),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    assert pathlib.Path("python-coverage-comment-action.txt").exists()

    output = {
        key: value
        for key, value in (
            line.split("=") for line in output_file.read_text().strip().splitlines()
        )
    }
    assert output == get_expected_output(comment_written=True, reference_coverage=True)


def test_action__pull_request__comment_disabled(
    pull_request_config,
    session,
    in_integration_env,
    output_file,
    summary_file,
    git,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        status_code=404,
    )
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(
            COMMENT_ON_PR=False,
            GITHUB_OUTPUT=output_file,
            GITHUB_STEP_SUMMARY=summary_file,
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    assert not pathlib.Path("python-coverage-comment-action.txt").exists()
    assert "Coverage for the whole project is 77.77%" in summary_file.read_text()

    output = {
        key: value
        for key, value in (
            line.split("=") for line in output_file.read_text().strip().splitlines()
        )
    }
    assert output == get_expected_output(
        comment_written=False, reference_coverage=False
    )


def test_action__pull_request__publish_pr_artifact(
    pull_request_config,
    session,
    in_integration_env,
    summary_file,
    git,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        status_code=404,
    )
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)
    session.register(
        "PUT",
        "/repos/py-cov-action/foobar/pulls/2/artifacts/Coverage%20report",
        json={"id": 1},
    )

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(
            COMMENT_ON_PR=False,
            PUBLISH_PR_ARTIFACT=True,
            GITHUB_SHA="abc",
            GITHUB_STEP_SUMMARY=summary_file,
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    request = session.get_request(
        "PUT", "/repos/py-cov-action/foobar/pulls/2/artifacts/Coverage%20report"
    )
    assert request is not None
    payload = json.loads(request.content)
    assert payload["type"] == "generic"
    assert payload["commit_oid"] == "abc"
    assert payload["body"] == summary_file.read_text()


def test_action__pull_request__job_summary_disabled(
    pull_request_config,
    session,
    in_integration_env,
    summary_file,
    git,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        status_code=404,
    )
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)
    session.register("GET", "/user", json={"login": "foo"})
    session.register("GET", "/repos/py-cov-action/foobar/issues/2/comments", json=[])
    session.register(
        "POST", "/repos/py-cov-action/foobar/issues/2/comments", status_code=200
    )

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(
            WRITE_JOB_SUMMARY=False, GITHUB_STEP_SUMMARY=summary_file
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    assert summary_file.read_text() == ""


def test_action__pull_request__post_comment__no_marker(
    pull_request_config,
    session,
    in_integration_env,
    get_logs,
    git,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )

    # No existing badge in this test
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        status_code=404,
    )

    # What is the diff of the PR
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(COMMENT_TEMPLATE="""foo"""),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 1
    assert get_logs("ERROR", "Marker not found")


def test_action__pull_request__annotations(
    pull_request_config,
    session,
    in_integration_env,
    capsys,
    git,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    # No existing badge in this test
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        status_code=404,
    )

    # What is the diff of the PR
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)

    # Who am I
    session.register("GET", "/user", json={"login": "foo"})
    # Are there already comments
    session.register("GET", "/repos/py-cov-action/foobar/issues/2/comments", json=[])

    # Post a new comment
    session.register(
        "POST", "/repos/py-cov-action/foobar/issues/2/comments", status_code=200
    )

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(ANNOTATE_MISSING_LINES=True),
        github_session=session,
        http_session=session,
        git=git,
    )
    expected = """::group::Annotations of lines with missing coverage
::warning file=foo.py,line=12,endLine=12,title=Missing coverage::Missing coverage on line 12
::endgroup::"""
    output = capsys.readouterr()

    assert result == 0
    assert output.err.strip() == expected


def test_action__pull_request__post_comment__template_error(
    pull_request_config,
    session,
    in_integration_env,
    get_logs,
    git,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )

    # No existing badge in this test
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        status_code=404,
    )

    # What is the diff of the PR
    session.register("GET", "/repos/py-cov-action/foobar/pulls/2", text=DIFF_STDOUT)

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(COMMENT_TEMPLATE="""{%"""),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 1
    assert get_logs("ERROR", "There was a rendering error")


@pytest.mark.parametrize("write_job_summary", [True, False])
def test_action__push__default_branch(
    write_job_summary,
    push_config,
    session,
    in_integration_env,
    get_logs,
    git,
    summary_file,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    session.register(
        "GET",
        "https://img.shields.io/static/v1?label=Coverage&message=77%25&color=orange",
        text="<this is a svg badge>",
    )

    git.register("branch --show-current", stdout="foo")
    git.register("reset --hard")
    git.register(
        "--config-env=http.extraheader=GIT_EXTRA_HEADER fetch origin python-coverage-comment-action-data"
    )
    git.register("switch python-coverage-comment-action-data")
    git.register("add endpoint.json")
    git.register("add data.json")
    git.register("add badge.svg")
    git.register("add htmlcov")
    git.register("add README.md")
    git.register("diff --staged --exit-code", returncode=1)
    git.register("commit --message 'ci: Update coverage data'")
    git.register("rev-parse HEAD", stdout="abc123")
    git.register(
        "--config-env=http.extraheader=GIT_EXTRA_HEADER push --porcelain origin python-coverage-comment-action-data"
    )
    git.register("switch foo")

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])
    fake_process.pass_command(
        ["coverage", "html", "--skip-empty", "--directory", fake_process.any()]
    )
    fake_process.pass_command(
        ["coverage", "report", "--format=markdown", "--show-missing"]
    )

    result = main.action(
        config=push_config(
            GITHUB_STEP_SUMMARY=summary_file, WRITE_JOB_SUMMARY=write_job_summary
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    assert not get_logs("INFO", "Skipping badge")
    assert get_logs("INFO", "Saving coverage files")

    log = get_logs("INFO", "Badge SVG available at")[0]
    expected = """You can browse the full coverage report at:
    https://htmlpreview.github.io/?https://github.com/py-cov-action/foobar/blob/python-coverage-comment-action-data/htmlcov/index.html

You can use the following URLs to display your badge:

- Badge SVG available at:
    https://raw.githubusercontent.com/py-cov-action/foobar/python-coverage-comment-action-data/badge.svg

- Badge from shields endpoint is easier to customize but doesn't work with private repo:
    https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/py-cov-action/foobar/python-coverage-comment-action-data/endpoint.json

- Badge from shields dynamic url (less useful but you never know):
    https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fpy-cov-action%2Ffoobar%2Fpython-coverage-comment-action-data%2Fendpoint.json

See more details and ready-to-copy-paste-markdown at:
    https://github.com/py-cov-action/foobar/tree/python-coverage-comment-action-data"""
    assert log == expected

    summary_content = summary_file.read_text()

    if not write_job_summary:
        assert summary_content == ""
        return

    assert "## Coverage report" in summary_content
    assert "Name" in summary_content
    assert "Stmts" in summary_content
    assert "Missing" in summary_content


def test_action__pull_request_closed_merged(
    pull_request_config,
    session,
    in_integration_env,
    get_logs,
    git,
    summary_file,
    pull_request_event_payload,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    session.register(
        "GET",
        "https://img.shields.io/static/v1?label=Coverage&message=77%25&color=orange",
        text="<this is a svg badge>",
    )

    git.register("branch --show-current", stdout="foo")
    git.register("reset --hard")
    git.register(
        "--config-env=http.extraheader=GIT_EXTRA_HEADER fetch origin python-coverage-comment-action-data"
    )
    git.register("switch python-coverage-comment-action-data")
    git.register("add endpoint.json")
    git.register("add data.json")
    git.register("add badge.svg")
    git.register("add htmlcov")
    git.register("add README.md")
    git.register("diff --staged --exit-code", returncode=1)
    git.register("commit --message 'ci: Update coverage data'")
    git.register("rev-parse HEAD", stdout="abc123")
    git.register(
        "--config-env=http.extraheader=GIT_EXTRA_HEADER push --porcelain origin python-coverage-comment-action-data"
    )
    git.register("switch foo")

    pull_request_event_payload.write_text(
        """{"action": "closed", "pull_request": {"merged": true}}"""
    )

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])
    fake_process.pass_command(
        ["coverage", "html", "--skip-empty", "--directory", fake_process.any()]
    )
    fake_process.pass_command(
        ["coverage", "report", "--format=markdown", "--show-missing"]
    )

    result = main.action(
        config=pull_request_config(
            GITHUB_STEP_SUMMARY=summary_file,
            GITHUB_EVENT_PATH=pull_request_event_payload,
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    assert get_logs("INFO", "Saving coverage files")


def test_action__push__default_branch__private(
    push_config,
    session,
    in_integration_env,
    get_logs,
    git,
    fake_process,
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "private"},
    )
    session.register(
        "GET",
        "https://img.shields.io/static/v1?label=Coverage&message=77%25&color=orange",
        text="<this is a svg badge>",
    )

    git.register("branch --show-current", stdout="foo")
    git.register("reset --hard")
    git.register(
        "--config-env=http.extraheader=GIT_EXTRA_HEADER fetch origin python-coverage-comment-action-data"
    )
    git.register("switch python-coverage-comment-action-data")
    git.register("add endpoint.json")
    git.register("add data.json")
    git.register("add badge.svg")
    git.register("add README.md")
    git.register("diff --staged --exit-code", returncode=1)
    git.register("commit --message 'ci: Update coverage data'")
    git.register("rev-parse HEAD", stdout="abc123")
    git.register(
        "--config-env=http.extraheader=GIT_EXTRA_HEADER push --porcelain origin python-coverage-comment-action-data"
    )
    git.register("switch foo")

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])
    fake_process.pass_command(
        ["coverage", "html", "--skip-empty", "--directory", fake_process.any()]
    )
    fake_process.pass_command(
        ["coverage", "report", "--format=markdown", "--show-missing"]
    )

    result = main.action(
        config=push_config(),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    assert not get_logs("INFO", "Skipping badge")
    assert get_logs("INFO", "Saving coverage files")

    log = get_logs("INFO", "Badge SVG available at")[0]
    expected = """You can use the following URLs to display your badge:

- Badge SVG available at:
    https://github.com/py-cov-action/foobar/raw/python-coverage-comment-action-data/badge.svg

See more details and ready-to-copy-paste-markdown at:
    https://github.com/py-cov-action/foobar/tree/python-coverage-comment-action-data"""
    assert log == expected


def test_action__workflow_run__no_pr_number(
    workflow_run_config, session, in_integration_env, get_logs
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )

    result = main.action(
        config=workflow_run_config(GITHUB_PR_RUN_ID=None),
        github_session=session,
        http_session=session,
        git=None,
    )

    assert result == 1
    assert get_logs("ERROR", "Missing input GITHUB_PR_RUN_ID")


def test_action__workflow_run__no_pr(
    workflow_run_config, session, in_integration_env, get_logs
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    session.register("GET", "/user", json={"login": "foo"})
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/actions/runs/123",
        json={
            "head_branch": "branch",
            "head_repository": {"owner": {"login": "bar/repo-name"}},
        },
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/pulls",
        match_params={
            "head": "bar/repo-name:branch",
            "sort": "updated",
            "direction": "desc",
            "state": "open",
        },
        json=[],
    )
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/pulls",
        match_params={
            "head": "bar/repo-name:branch",
            "sort": "updated",
            "direction": "desc",
            "state": "all",
        },
        json=[],
    )

    result = main.action(
        config=workflow_run_config(),
        github_session=session,
        http_session=session,
        git=None,
    )

    assert result == 1
    assert get_logs("ERROR", "The PR cannot be found")


def test_action__workflow_run__no_artifact(
    workflow_run_config, session, in_integration_env, get_logs
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    session.register("GET", "/user", json={"login": "foo"})
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/actions/runs/123",
        json={
            "head_branch": "branch",
            "head_repository": {"owner": {"login": "bar/repo-name"}},
        },
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/pulls",
        match_params={
            "head": "bar/repo-name:branch",
            "sort": "updated",
            "direction": "desc",
            "state": "open",
        },
        json=[{"number": 456}],
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/actions/runs/123/artifacts",
        match_params={"page": "1"},
        json={"artifacts": [{"name": "wrong_name"}], "total_count": 1},
    )

    result = main.action(
        config=workflow_run_config(),
        github_session=session,
        http_session=session,
        git=None,
    )

    assert result == 0
    assert get_logs("INFO", "Artifact was not found")


def test_action__workflow_run__post_comment(
    workflow_run_config, session, in_integration_env, get_logs, zip_bytes, summary_file
):
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    session.register("GET", "/user", json={"login": "foo"})
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/actions/runs/123",
        json={
            "head_branch": "branch",
            "head_repository": {"owner": {"login": "bar/repo-name"}},
        },
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/pulls",
        match_params={
            "head": "bar/repo-name:branch",
            "sort": "updated",
            "direction": "desc",
            "state": "open",
        },
        json=[{"number": 456}],
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/actions/runs/123/artifacts",
        match_params={"page": "1"},
        json={
            "artifacts": [{"name": "python-coverage-comment-action", "id": 789}],
            "total_count": 1,
        },
    )

    session.register(
        "GET",
        "/repos/py-cov-action/foobar/actions/artifacts/789/zip",
        content=zip_bytes(
            filename="python-coverage-comment-action.txt", content="Hey!"
        ),
    )

    session.register("GET", "/repos/py-cov-action/foobar/issues/456/comments", json=[])

    session.register(
        "POST",
        "/repos/py-cov-action/foobar/issues/456/comments",
        json={"body": "Hey!"},
    )

    result = main.action(
        config=workflow_run_config(GITHUB_STEP_SUMMARY=summary_file),
        github_session=session,
        http_session=session,
        git=None,
    )

    assert result == 0
    assert get_logs("INFO", "Comment file found in artifact, posting to PR")
    assert get_logs("INFO", "Comment posted in PR")
    assert summary_file.read_text() == ""


def test_action__pull_request__diff_too_large(
    pull_request_config,
    session,
    in_integration_env,
    output_file,
    summary_file,
    git,
    get_logs,
    fake_process,
):
    """Test that when the diff is too large, a warning is shown in the comment."""
    session.register(
        "GET",
        "/repos/py-cov-action/foobar",
        json={"default_branch": "main", "visibility": "public"},
    )
    # No existing badge in this test
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/contents/data.json",
        match_params={"ref": "python-coverage-comment-action-data"},
        status_code=404,
    )

    # Who am I
    session.register("GET", "/user", json={"login": "foo"})
    # Are there already comments
    session.register("GET", "/repos/py-cov-action/foobar/issues/2/comments", json=[])

    comment = None

    # Post a new comment
    session.register(
        "POST",
        "/repos/py-cov-action/foobar/issues/2/comments",
        status_code=200,
    )

    # The diff is too large - returns 406 with error
    error_response = {
        "message": "Sorry, the diff exceeded the maximum number of files (300).",
        "errors": [{"resource": "PullRequest", "field": "diff", "code": "too_large"}],
        "documentation_url": "https://docs.github.com/rest/pulls/pulls#list-pull-requests-files",
        "status": "406",
    }
    session.register(
        "GET",
        "/repos/py-cov-action/foobar/pulls/2",
        json=error_response,
        status_code=406,
    )

    fake_process.pass_command(["coverage", "combine"])
    fake_process.pass_command(["coverage", "json", "-o", "-"])

    result = main.action(
        config=pull_request_config(
            GITHUB_OUTPUT=output_file, GITHUB_STEP_SUMMARY=summary_file
        ),
        github_session=session,
        http_session=session,
        git=git,
    )
    assert result == 0

    comment = json.loads(
        session.get_request(
            "POST", "/repos/py-cov-action/foobar/issues/2/comments"
        ).content.decode()
    )["body"]

    # Check that a warning was logged
    assert get_logs("WARNING", "too large")

    # Comment was posted successfully, no fallback file should exist
    assert not pathlib.Path("python-coverage-comment-action.txt").exists()

    # Check that the error message is in the comment
    assert "too large" in comment
    assert "maximum 300 files" in comment
    # Check that the warning block is in the comment
    assert "[!WARNING]" in comment
    # Check the N/A badge is shown for PR coverage (URL-encoded in badge URL)
    assert "PR%20Coverage-N/A-grey" in comment
