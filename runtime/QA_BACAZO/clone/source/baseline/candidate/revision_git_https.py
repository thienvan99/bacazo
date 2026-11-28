"""QA-only, opt-in Git Smart HTTPS revision discovery for two public repositories.

One bounded ``git ls-remote`` per repository, never a GitHub REST API call.
No network on import, no git checkout, no token, no source admission or re-pin.
The returned SHA remains subject to the existing pinned-raw-file capture gates.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

from candidate.https_capture import CaptureError

REPOSITORIES = frozenset((
    'openfootball/football.json',
    'oladeeayo/open-matchday',
))
_REVISION_LINE = re.compile(rb'([0-9a-f]{40})\trefs/heads/master\n?')


def _require_qa_clone():
    # This gate is independent of the command-line runner, so an environment
    # variable cannot silently enable the alternate source in production.
    source = Path(__file__).resolve().parents[2]
    if (source.name.lower() != 'source'
            or source.parent.name.lower() != 'clone'
            or 'qa' not in source.parent.parent.name.lower()
            or not (source / 'app38.py').is_file()):
        raise CaptureError('GIT_REVISION_QA_CLONE_ONLY')


def _git_environment():
    env = dict(os.environ)
    # Git must not use stored personal tokens, Git credential managers, or
    # Git configs that can disable TLS verification or add alternate remotes.
    for key in tuple(env):
        if (key.startswith('GIT_CONFIG_') or key.startswith('GIT_SSL_')
                or key in ('GIT_ASKPASS', 'SSH_ASKPASS', 'GIT_CURL_VERBOSE',
                           'GIT_TRACE', 'GIT_TRACE_CURL', 'GIT_SSH',
                           'GIT_SSH_COMMAND', 'GIT_EXEC_PATH', 'BALL20V2_GITHUB_API_TOKEN')):
            env.pop(key, None)
    env.update({
        'GIT_CONFIG_NOSYSTEM': '1',
        'GIT_CONFIG_GLOBAL': os.devnull,
        'GIT_CONFIG_SYSTEM': os.devnull,
        'GIT_TERMINAL_PROMPT': '0',
        'GCM_INTERACTIVE': 'never',
    })
    return env


def fetch_git_https_revision(repository: str, *, run=subprocess.run) -> str:
    from candidate.transport_plan import require_capture_authorization
    require_capture_authorization()
    _require_qa_clone()
    if repository not in REPOSITORIES:
        raise CaptureError('GIT_REVISION_REPOSITORY_NOT_ALLOWED')
    # No shell, no variables in URL, no user-controlled ref or options.
    command = [
        'git', '-c', 'http.sslVerify=true',
        '-c', 'http.followRedirects=false',
        '-c', 'credential.helper=',
        '-c', 'core.askPass=',
        '-c', 'protocol.version=0',
        'ls-remote', '--heads', '--exit-code',
        f'https://github.com/{repository}.git', 'refs/heads/master',
    ]
    try:
        completed = run(command, stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        env=_git_environment(), timeout=25, check=False)
    except FileNotFoundError as exc:
        raise CaptureError('GITHUB_GIT_NOT_INSTALLED') from exc
    except (OSError, subprocess.TimeoutExpired, subprocess.SubprocessError) as exc:
        raise CaptureError('GITHUB_GIT_TRANSPORT_FAILED') from exc
    require_capture_authorization()
    if completed.returncode != 0:
        raise CaptureError('GITHUB_GIT_TRANSPORT_FAILED')
    data = completed.stdout
    if type(data) is not bytes or len(data) > 128:
        raise CaptureError('GITHUB_GIT_INVALID_REVISION')
    match = _REVISION_LINE.fullmatch(data)
    if match is None:
        raise CaptureError('GITHUB_GIT_INVALID_REVISION')
    return match.group(1).decode('ascii')
