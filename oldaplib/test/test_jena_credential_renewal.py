"""Offline credential-renewal and transaction-ownership regressions.

These tests use real password verification and signed JWTs with synthetic user
records. No database, Redis, shared service or production credentials participate.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from uuid import uuid4

import bcrypt
import jwt
import pytest

from oldaplib.src.authentication import AuthorizationContext, TokenCodec, TokenSettings
from oldaplib.src.iconnection import IConnection
from oldaplib.src.jena_connection import JenaConnection, JenaSettings
from oldaplib.src.userdataclass import UserData
from oldaplib.src.in_project import InProjectClass
from oldaplib.src.enums.adminpermissions import AdminPermission
from oldaplib.src.helpers.oldaperror import OldapError, OldapErrorConfiguration, OldapErrorNoPermission
from oldaplib.src.xsd.iri import Iri
from oldaplib.src.xsd.xsd_boolean import Xsd_boolean
from oldaplib.src.xsd.xsd_ncname import Xsd_NCName
from oldaplib.src.xsd.xsd_string import Xsd_string

PASSWORD = 'fixture-only-secret'
HASH = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()
SETTINGS = JenaSettings('http://127.0.0.1:1/tx', 'fixture-service', 'fixture-bootstrap', 'fixture-admin', 5)
CODEC = TokenCodec(TokenSettings(access_secret='fixture-access-secret-at-least-32-bytes'))


def user(**overrides):
    """Make an authenticated subject whose mutable security fields are test inputs."""
    values = dict(userIri=Iri('https://example.org/users/alice'), userId=Xsd_NCName('alice'),
                  familyName=Xsd_string('Example'), givenName=Xsd_string('Alice'),
                  email=Xsd_string('alice@example.org'), credentials=Xsd_string(HASH),
                  isActive=Xsd_boolean(True), authVersion=7,
                  inProject=InProjectClass({'oldap:SystemProject': {AdminPermission.ADMIN_CREATE}}),
                  hasRole={'oldap:GenericViewRole': 'oldap:DATA_VIEW'})
    values.update(overrides)
    return UserData(**values)


def login(con, **kwargs):
    """Substitute initial bootstrap only; the renewal path remains real."""
    IConnection.__init__(con, context_name='JENA_RENEWAL_FIXTURE')
    con._userdata = AuthorizationContext.from_user_data(user())
    con._auth_version = 7
    con._Connection__token_codec = CODEC
    con._token = CODEC.issue_access_token(con._userdata)


def connection(provider=None):
    """Return an opted-in client with a synthetic initial credential login."""
    provider = provider if provider is not None else Mock(return_value=PASSWORD)
    with patch.object(JenaSettings, 'from_environment', return_value=SETTINGS), \
            patch('oldaplib.src.connection.Connection.__init__', login):
        con = JenaConnection(userId='alice', credentials=PASSWORD, credential_provider=provider)
    con._http.close()
    con._http = Mock()
    con._http.post.return_value = Mock(status_code=200, text='{"head": {"vars": []}, "results": {"bindings": []}}')
    con._renew_at = 0  # Cross the locally issued token's renewal boundary.
    return con, provider


def fresh_record(record=None):
    """Inject only the decoded bootstrap row, retaining query/HTTP and bcrypt."""
    return patch('oldaplib.src.jena_connection.UserData.from_query', return_value=record or user())


def test_expired_long_job_renews_once_before_read_without_retaining_password():
    con, provider = connection()
    con._token = CODEC.issue_access_token(con.userdata, now=datetime.now(timezone.utc) - timedelta(minutes=16))
    expired = con.token
    with fresh_record():
        con._send('READ', 'ASK {}')
        con._send('READ', 'ASK {}')
    assert provider.call_count == 1
    calls = con._http.post.call_args_list
    assert len(calls) == 3  # Fresh user bootstrap, then each requested read exactly once.
    assert calls[0].args[0].endswith('/bootstrap')
    assert 'Authorization' not in calls[0].kwargs['headers']
    assert con.token != expired
    assert all(call.kwargs['headers']['Authorization'] == 'Bearer ' + con.token for call in calls[1:])
    assert CODEC.decode_access_token(con.token).userIri == con.userIri
    assert PASSWORD not in vars(con).values()


@pytest.mark.parametrize('operation,uncertain', [('UPDATE', False), ('STATUS', True)])
def test_renewal_retains_active_or_uncertain_session_and_sends_operation_once(operation, uncertain):
    con, _ = connection()
    session = uuid4()
    con._session_id, con._transaction_url, con._uncertain = session, '/receipt/' + str(session), uncertain
    if operation == 'STATUS':
        con._token = CODEC.issue_access_token(con.userdata, now=datetime.now(timezone.utc) - timedelta(minutes=16))
    with fresh_record():
        con._send(operation, 'fixture body')
    assert con._session_id == session and con._transaction_url == '/receipt/' + str(session)
    assert con._uncertain is uncertain
    assert con._http.post.call_count == 2
    assert con._http.post.call_args.args[0].endswith('/' + operation + '/' + str(session))


@pytest.mark.parametrize('change', [
    {'isActive': Xsd_boolean(False)}, {'authVersion': 8},
    {'credentials': Xsd_string(bcrypt.hashpw(b'changed-password', bcrypt.gensalt(rounds=4)).decode())},
    {'userIri': Iri('https://example.org/users/replacement')}, {'userId': Xsd_NCName('replacement')},
    {'hasRole': {'oldap:GenericViewRole': 'oldap:DATA_UPDATE'}},
    {'inProject': InProjectClass({'oldap:SystemProject': {AdminPermission.ADMIN_OLDAP}})},
])
def test_revoked_or_changed_authority_prevents_requested_operation(change):
    con, _ = connection()
    con._token = CODEC.issue_access_token(con.userdata, now=datetime.now(timezone.utc) - timedelta(minutes=16))
    initial = con.token
    con._session_id, con._transaction_url, con._uncertain = 'owned', '/receipt/owned', True
    with fresh_record(user(**change)), pytest.raises(OldapErrorNoPermission):
        con._send('STATUS')
    assert con.token == initial
    assert (con._session_id, con._transaction_url, con._uncertain) == ('owned', '/receipt/owned', True)
    assert con._http.post.call_count == 1  # Bootstrap only, no authenticated request.


@pytest.mark.parametrize('provider', [Mock(return_value=None), Mock(return_value=''),
                                      Mock(side_effect=OSError('fixture-only-secret/private/path'))])
def test_missing_provider_credentials_and_exceptions_fail_without_leaking(provider):
    con, _ = connection(provider)
    with pytest.raises(OldapErrorConfiguration) as error:
        con._send('READ')
    assert PASSWORD not in str(error.value) and '/private/path' not in str(error.value)
    con._http.post.assert_not_called()


def test_wrong_password_is_refused_without_retaining_or_exposing_it():
    con, _ = connection(Mock(return_value='wrong-secret'))
    with fresh_record(), pytest.raises(OldapErrorNoPermission) as error:
        con._send('READ')
    assert 'wrong-secret' not in str(error.value)
    assert 'wrong-secret' not in vars(con).values()
    assert con._http.post.call_count == 1


def test_begin_proof_failure_does_not_allocate_transaction_or_uncertainty():
    con, _ = connection(Mock(return_value=None))
    with patch('oldaplib.src.jena_connection.transaction_opened') as opened, \
            pytest.raises(OldapErrorConfiguration):
        con.transaction_start()
    opened.assert_not_called()
    assert con._session_id is None and con._transaction_url is None and not con._uncertain


def test_rejected_update_is_not_replayed_after_successful_renewal():
    con, _ = connection()
    con._http.post.side_effect = [Mock(status_code=200, text='{"head": {"vars": []}, "results": {"bindings": []}}'), Mock(status_code=401, text='private response')]
    with fresh_record(), pytest.raises(OldapError) as error:
        con._send('UPDATE', 'fixture mutation')
    assert str(error.value) == 'Jena UPDATE refused (HTTP 401).'
    assert con._http.post.call_count == 2


@pytest.mark.parametrize('kwargs', [dict(token='fixture-token', userId='alice', credentials=PASSWORD),
                                    dict(userId='unknown', credentials=PASSWORD), dict(userId='alice')])
def test_token_only_anonymous_or_missing_initial_proof_cannot_opt_in(kwargs):
    with patch.object(JenaSettings, 'from_environment') as settings, pytest.raises(OldapErrorConfiguration):
        JenaConnection(credential_provider=lambda: PASSWORD, **kwargs)
    settings.assert_not_called()


def test_token_backed_connection_without_provider_remains_nonrenewable():
    with patch.object(JenaSettings, 'from_environment', return_value=SETTINGS), \
            patch('oldaplib.src.connection.Connection.__init__', login):
        con = JenaConnection(token='fixture-token')
    con._http.close()
    con._http = Mock()
    con._http.post.return_value = Mock(status_code=401, text='expired')
    with pytest.raises(OldapError):
        con._send('READ')
    assert con._http.post.call_count == 1


def test_locally_mutated_grants_cannot_survive_renewal():
    con, _ = connection()
    con._userdata = AuthorizationContext.from_user_data(user(hasRole={}))
    with fresh_record(), pytest.raises(OldapErrorNoPermission):
        con._send('READ')
    assert con._http.post.call_count == 1


def test_begin_does_not_recheck_renewal_after_registering_ownership():
    con, provider = connection(Mock(return_value=None))
    con._renew_at = 1
    with patch('oldaplib.src.jena_connection.time.time', side_effect=[0, 2]) as clock, \
            patch('oldaplib.src.jena_connection.transaction_opened') as opened:
        con.transaction_start()
    assert clock.call_count == 1
    provider.assert_not_called()
    opened.assert_called_once()
    assert con._http.post.call_count == 1
    assert '/BEGIN/' in con._http.post.call_args.args[0]
    assert con.in_transaction() and not con._uncertain


def test_bootstrap_never_invokes_expired_credential_provider():
    con, provider = connection(Mock(return_value=None))
    con._send('BOOTSTRAP', 'ASK {}', bootstrap=True)
    provider.assert_not_called()
    assert con._http.post.call_count == 1
    assert con._http.post.call_args.args[0].endswith('/bootstrap')


@pytest.mark.parametrize('operation,outcome', [('COMMIT', 'committed'), ('ABORT', 'aborted')])
def test_transaction_end_renews_once_for_same_session_then_closes(operation, outcome):
    con, provider = connection()
    session = uuid4()
    con._session_id, con._transaction_url = session, '/receipt/' + str(session)
    con._http.post.side_effect = [Mock(status_code=200, text='{"head":{"vars":[]},"results":{"bindings":[]}}'),
                                  Mock(status_code=200, text=outcome)]
    end = con.transaction_commit if operation == 'COMMIT' else con.transaction_abort
    if operation == 'ABORT':
        con._token = CODEC.issue_access_token(con.userdata, now=datetime.now(timezone.utc) - timedelta(minutes=16))
    with fresh_record(), patch('oldaplib.src.mutation_gate.transaction_closed') as closed:
        end()
    assert provider.call_count == 1 and con._http.post.call_count == 2
    assert con._http.post.call_args.args[0].endswith('/' + operation + '/' + str(session))
    closed.assert_called_once_with('/receipt/' + str(session))
    assert not con.in_transaction() and not con._uncertain


@pytest.mark.parametrize('operation', ['COMMIT', 'ABORT'])
def test_transaction_end_provider_failure_retains_known_active_ownership(operation):
    con, _ = connection(Mock(return_value=None))
    con._session_id, con._transaction_url = 'owned', '/receipt/owned'
    end = con.transaction_commit if operation == 'COMMIT' else con.transaction_abort
    con._token = CODEC.issue_access_token(con.userdata, now=datetime.now(timezone.utc) - timedelta(minutes=16))
    with patch('oldaplib.src.mutation_gate.mark_gate_uncertain') as uncertain, \
            pytest.raises(OldapErrorConfiguration):
        end()
    uncertain.assert_not_called()
    con._http.post.assert_not_called()
    assert (con._session_id, con._transaction_url, con._uncertain) == ('owned', '/receipt/owned', False)


def test_uncertain_commit_renews_only_for_status_without_replaying_commit():
    con, provider = connection()
    session = uuid4()
    con._session_id, con._transaction_url, con._uncertain = session, '/receipt/' + str(session), True
    con._http.post.side_effect = [Mock(status_code=200, text='{"head":{"vars":[]},"results":{"bindings":[]}}'),
                                  Mock(status_code=200, text='committed')]
    con._token = CODEC.issue_access_token(con.userdata, now=datetime.now(timezone.utc) - timedelta(minutes=16))
    with fresh_record(), patch('oldaplib.src.mutation_gate.transaction_closed'):
        con.transaction_commit()
    assert provider.call_count == 1 and con._http.post.call_count == 2
    assert con._http.post.call_args.args[0].endswith('/STATUS/' + str(session))
    assert not con.in_transaction() and not con._uncertain


@pytest.mark.parametrize('failed_operation', ['UPDATE', 'COMMIT'])
def test_failed_proactive_provider_does_not_block_rollback_with_valid_original_token(failed_operation):
    con, provider = connection(Mock(side_effect=OSError('private credential unavailable')))
    con._session_id, con._transaction_url = 'owned', '/receipt/owned'
    original = con.token
    with pytest.raises(OldapErrorConfiguration):
        if failed_operation == 'UPDATE':
            con.transaction_update('fixture mutation')
        else:
            con.transaction_commit()
    assert not con._uncertain and con.in_transaction()
    con._http.post.return_value = Mock(status_code=200, text='aborted')
    with patch('oldaplib.src.mutation_gate.transaction_closed'):
        con.transaction_abort()
    assert provider.call_count == 1 and con._http.post.call_count == 1
    assert con._http.post.call_args.args[0].endswith('/ABORT/owned')
    assert con._http.post.call_args.kwargs['headers']['Authorization'] == 'Bearer ' + original
    assert not con.in_transaction()


def test_changed_permissions_deny_commit_but_allow_rollback_with_valid_original_token():
    con, provider = connection()
    con._session_id, con._transaction_url = 'owned', '/receipt/owned'
    original = con.token
    with fresh_record(user(hasRole={})), pytest.raises(OldapErrorNoPermission):
        con.transaction_commit()
    con._http.post.return_value = Mock(status_code=200, text='aborted')
    with patch('oldaplib.src.mutation_gate.transaction_closed'):
        con.transaction_abort()
    assert provider.call_count == 1 and con._http.post.call_count == 2
    assert con._http.post.call_args.args[0].endswith('/ABORT/owned')
    assert con._http.post.call_args.kwargs['headers']['Authorization'] == 'Bearer ' + original


def test_uncertain_status_uses_valid_original_token_without_renewal_authority():
    con, provider = connection(Mock(return_value=None))
    con._session_id, con._transaction_url, con._uncertain = 'owned', '/receipt/owned', True
    original = con.token
    con._http.post.return_value = Mock(status_code=200, text='committed')
    with patch('oldaplib.src.mutation_gate.transaction_closed'):
        con.transaction_commit()
    provider.assert_not_called()
    assert con._http.post.call_count == 1
    assert con._http.post.call_args.args[0].endswith('/STATUS/owned')
    assert con._http.post.call_args.kwargs['headers']['Authorization'] == 'Bearer ' + original
