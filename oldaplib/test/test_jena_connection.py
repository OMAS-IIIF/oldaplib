"""Offline failure semantics for the opt-in transport; no database or Redis I/O."""
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
import requests

from oldaplib.src.jena_connection import JenaConnection, JenaSettings
from oldaplib.src.helpers.oldaperror import OldapError, OldapErrorConfiguration, OldapErrorUpdateFailed


def connection():
    """Bypass credential bootstrap to test only session state transitions."""
    con = object.__new__(JenaConnection)
    con._http = requests.Session()
    con._jena = JenaSettings('http://localhost:9999/tx', 'service', 'bootstrap', 'admin', 60)
    con._session_id = uuid4()
    con._transaction_url = f'{con._jena.url}/STATUS/{con._session_id}'
    con._uncertain = False
    return con


def test_lost_commit_reply_is_resolved_only_by_receipt():
    con = connection()
    con._send = Mock(side_effect=[OldapErrorConfiguration('lost'), 'committed'])
    con.transaction_commit()
    assert [call.args[0] for call in con._send.call_args_list] == ['COMMIT', 'STATUS']
    assert not con.in_transaction()
    assert not con._uncertain


def test_unknown_commit_retains_session_and_never_replays():
    con = connection()
    con._send = Mock(side_effect=[OldapErrorConfiguration('lost'), 'unknown', 'committed'])
    with pytest.raises(OldapErrorConfiguration):
        con.transaction_commit()
    assert con.in_transaction() and con._uncertain
    with pytest.raises(OldapErrorConfiguration):
        con.transaction_abort()
    with pytest.raises(OldapError):
        con.transaction_start()
    con.transaction_commit()
    assert [call.args[0] for call in con._send.call_args_list] == ['COMMIT', 'STATUS', 'STATUS']
    assert not con.in_transaction()


def test_interruption_during_commit_blocks_cleanup_abort():
    con = connection()
    con._send = Mock(side_effect=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        con.transaction_commit()
    with pytest.raises(OldapErrorConfiguration):
        con.transaction_abort()
    con._send.assert_called_once_with('COMMIT')
    assert con.in_transaction() and con._uncertain


def test_nested_start_does_not_send_or_abandon_transaction():
    con = connection()
    original = con._transaction_url
    con._send = Mock()
    with pytest.raises(OldapError):
        con.transaction_start()
    assert con._transaction_url == original
    con._send.assert_not_called()


@pytest.mark.parametrize('timeout', ['0', '-1', 'nan', 'inf', '3601', 'invalid'])
def test_invalid_timeout_fails_before_transport(monkeypatch, timeout):
    for key, value in {'URL': 'http://localhost:9999/tx', 'SERVICE_KEY': 'secret',
                       'BOOTSTRAP_KEY': 'secret', 'FULLTEXT_KEY': 'secret', 'TIMEOUT': timeout}.items():
        monkeypatch.setenv('OLDAP_JENA_' + key, value)
    with pytest.raises(OldapErrorConfiguration):
        JenaSettings.from_environment()


def test_bootstrap_does_not_follow_redirect_or_leak_body():
    con = connection()
    with patch('oldaplib.src.jena_connection.requests.Session.post', return_value=Mock(status_code=302, text='secret')) as post:
        with pytest.raises(OldapErrorConfiguration, match='uncertain') as error:
            con._send('BOOTSTRAP', 'ASK {}', bootstrap=True)
    assert 'secret' not in str(error.value)
    assert post.call_count == 1
    assert post.call_args.kwargs['allow_redirects'] is False
    assert post.call_args.kwargs['data'] == b'ASK {}'
    assert 'Authorization' not in post.call_args.kwargs['headers']


@pytest.mark.parametrize('operation, outcome', [('COMMIT', 'aborted'), ('ABORT', 'committed')])
def test_confirmed_opposite_outcome_closes_gate_transaction_and_reports_failure(operation, outcome):
    con = connection()
    url = con._transaction_url
    con._send = Mock(side_effect=[OldapErrorConfiguration('lost'), outcome])
    end = con.transaction_commit if operation == 'COMMIT' else con.transaction_abort
    with patch('oldaplib.src.mutation_gate.transaction_closed') as closed, \
            patch('oldaplib.src.mutation_gate.mark_gate_uncertain') as uncertain:
        with pytest.raises(OldapErrorUpdateFailed, match=outcome):
            end()
    closed.assert_called_once_with(url)
    uncertain.assert_not_called()
    assert not con.in_transaction() and not con._uncertain
    assert [call.args[0] for call in con._send.call_args_list] == [operation, 'STATUS']


@pytest.mark.parametrize('abort_reply', [OldapErrorConfiguration('lost'), 'inactive'])
def test_confirmed_abort_after_ambiguous_response_releases_ownership(abort_reply):
    con = connection()
    url = con._transaction_url
    con._send = Mock(side_effect=[abort_reply, 'aborted'])
    with patch('oldaplib.src.mutation_gate.transaction_closed') as closed:
        con.transaction_abort()
    closed.assert_called_once_with(url)
    assert not con.in_transaction() and not con._uncertain
    assert [call.args[0] for call in con._send.call_args_list] == ['ABORT', 'STATUS']


@pytest.mark.parametrize('status_reply', ['unknown', 'active', OldapErrorConfiguration('unavailable')])
def test_lost_abort_reply_preserves_unresolved_ownership(status_reply):
    con = connection()
    con._send = Mock(side_effect=[OldapErrorConfiguration('lost'), status_reply])
    with patch('oldaplib.src.mutation_gate.mark_gate_uncertain') as uncertain:
        with pytest.raises(OldapErrorConfiguration):
            con.transaction_abort()
        uncertain.assert_called_once_with()
    assert con.in_transaction() and con._uncertain
    with pytest.raises(OldapErrorConfiguration):
        con.transaction_update('INSERT DATA {}')
    assert [call.args[0] for call in con._send.call_args_list] == ['ABORT', 'STATUS']


@pytest.mark.parametrize('active', [False, True])
def test_native_export_uses_current_transaction_when_available(active):
    con = connection()
    if not active:
        con._transaction_url = None
    con._send = Mock(return_value='native TriG')
    assert con._project_graph_export('demo', ['data']) == 'native TriG'
    assert con._send.call_args.args[0] == ('EXPORT_GRAPHS' if active else 'READ_GRAPHS')


def test_native_export_refuses_uncertain_session_without_sending():
    con = connection()
    con._uncertain = True
    con._send = Mock()
    with pytest.raises(OldapErrorConfiguration):
        con._project_graph_export('demo', ['data'])
    con._send.assert_not_called()


def idle_connection():
    """Prepare an authenticated transport without bootstrap or real storage."""
    con = connection()
    con._transaction_url = None
    con._session_id = None
    con._token = 'synthetic-access-token'
    return con


def test_refused_begin_retries_fresh_ids_and_balances_ownership():
    con = idle_connection()
    with patch('oldaplib.src.jena_connection.requests.Session.post', side_effect=[
        Mock(status_code=409), Mock(status_code=409), Mock(status_code=200, text='active')
    ]) as post, patch('oldaplib.src.jena_connection.time.sleep') as sleep, \
            patch('oldaplib.src.jena_connection.transaction_opened') as opened, \
            patch('oldaplib.src.jena_connection.transaction_closed') as closed:
        con.transaction_start()
    urls = [call.args[0] for call in post.call_args_list]
    assert len(set(urls)) == 3
    assert all('/BEGIN/' in url for url in urls)
    assert [call.args[0] for call in sleep.call_args_list] == [0.05, 0.1]
    assert closed.call_args_list == opened.call_args_list[:2]
    assert opened.call_args_list[-1].args[0] == con._transaction_url
    assert con.in_transaction() and not con._uncertain


def test_persistent_begin_refusal_is_bounded_and_leaves_no_owner():
    from oldaplib.src.helpers.oldaperror import OldapErrorAlreadyExists
    con = idle_connection()
    with patch('oldaplib.src.jena_connection.requests.Session.post', return_value=Mock(status_code=409)) as post, \
            patch('oldaplib.src.jena_connection.time.sleep') as sleep, \
            patch('oldaplib.src.jena_connection.transaction_opened') as opened, \
            patch('oldaplib.src.jena_connection.transaction_closed') as closed:
        with pytest.raises(OldapErrorAlreadyExists):
            con.transaction_start()
    assert post.call_count == 5
    assert [call.args[0] for call in sleep.call_args_list] == [0.05, 0.1, 0.2, 0.4]
    assert opened.call_args_list == closed.call_args_list
    assert not con.in_transaction() and not con._uncertain
    assert con._session_id is None


@pytest.mark.parametrize('failure', [401, 403, 500, 503, 'timeout', 'connection'])
@pytest.mark.parametrize('prior_refusal', [False, True])
def test_other_begin_failures_never_retry_and_retain_uncertain_owner(failure, prior_refusal):
    import requests
    con = idle_connection()
    error = (requests.Timeout('private URL') if failure == 'timeout' else
             requests.ConnectionError('private URL') if failure == 'connection' else
             Mock(status_code=failure))
    replies = ([Mock(status_code=409)] if prior_refusal else []) + [error]
    with patch('oldaplib.src.jena_connection.requests.Session.post', side_effect=replies) as post, \
            patch('oldaplib.src.jena_connection.time.sleep') as sleep, \
            patch('oldaplib.src.jena_connection.transaction_opened') as opened, \
            patch('oldaplib.src.jena_connection.transaction_closed') as closed:
        with pytest.raises(OldapError):
            con.transaction_start()
        with pytest.raises(OldapError):
            con.transaction_start()
    assert post.call_count == 1 + int(prior_refusal)
    assert sleep.call_count == int(prior_refusal)
    assert closed.call_args_list == opened.call_args_list[:-1]
    assert con.in_transaction() and con._uncertain
    assert con._transaction_url == opened.call_args_list[-1].args[0]


def test_update_conflict_is_not_retried():
    from oldaplib.src.helpers.oldaperror import OldapErrorAlreadyExists
    con = connection()
    con._token = 'synthetic-access-token'
    with patch('oldaplib.src.jena_connection.requests.Session.post', return_value=Mock(status_code=409)) as post, \
            patch('oldaplib.src.jena_connection.time.sleep') as sleep:
        with pytest.raises(OldapErrorAlreadyExists):
            con.transaction_update('INSERT DATA {}')
    assert post.call_count == 1
    assert '/UPDATE/' in post.call_args.args[0]
    sleep.assert_not_called()


@pytest.mark.parametrize('error, outcome', [
    (requests.Timeout, 'timeout'),
    (requests.ConnectionError, 'connection'),
    (requests.RequestException, 'transport'),
])
def test_transport_failure_correlation_without_replay_or_sensitive_text(caplog, error, outcome):
    """Only the bounded category and ID may cross into diagnostic records."""
    from oldaplib.src.jena_diagnostics import request_id

    con = connection()
    con._token = 'private-user-token'
    con._http = Mock()
    con._http.post.side_effect = error('private-error')
    identifier = uuid4().hex
    binding = request_id.set(identifier)
    try:
        with pytest.raises(OldapErrorConfiguration):
            con._send('READ', 'private-query')
    finally:
        request_id.reset(binding)
    con._http.post.assert_called_once()
    assert con._http.post.call_args.kwargs['headers']['X-Request-ID'] == identifier
    assert f'request_id={identifier} operation=READ status=0 outcome={outcome} elapsed_ms=' in caplog.text
    assert 'private-' not in caplog.text
    assert str(con._session_id) not in caplog.text


def test_success_logging_is_opt_in_and_rejects_invalid_ids(caplog, monkeypatch):
    """Legacy callers receive a safe generated ID even without a Flask context."""
    import logging
    from oldaplib.src.jena_diagnostics import request_id

    caplog.set_level(logging.INFO, logger='oldaplib.src.jena_diagnostics')
    con = connection()
    con._http = Mock()
    con._http.post.return_value.status_code = 200
    con._http.post.return_value.text = 'private-response'
    monkeypatch.delenv('OLDAP_JENA_DIAGNOSTICS', raising=False)
    con._send('BOOTSTRAP', 'private-read', bootstrap=True)
    assert 'jena_transport' not in caplog.text
    monkeypatch.setenv('OLDAP_JENA_DIAGNOSTICS', '1')
    binding = request_id.set('private-invalid-id')
    try:
        con._send('BOOTSTRAP', 'private-read', bootstrap=True)
    finally:
        request_id.reset(binding)
    identifier = con._http.post.call_args.kwargs['headers']['X-Request-ID']
    assert len(identifier) == 32 and identifier.isalnum()
    assert f'request_id={identifier} operation=BOOTSTRAP status=200 outcome=ok' in caplog.text
    assert 'private-' not in caplog.text
