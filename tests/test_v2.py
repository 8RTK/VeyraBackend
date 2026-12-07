from uuid import uuid4
from unittest.mock import patch
import pytest
from sqlalchemy import select, text
from app.models import Account, Transfer, DeviceBinding
from test_auth import auth_client, register, headers, PASSWORD, pytestmark


def test_accounts_transfer_and_pin(auth_client):
    client, _, _ = auth_client
    register(client)
    auth = headers(client)
    first = client.get('/accounts/me', headers=auth).json()
    second = client.post('/accounts', headers=auth, json={'currency':'PLN','name':'Oszczędności'})
    assert second.status_code == 201
    assert second.json()['balance'] == '0.00'
    assert second.json()['is_default'] is False
    body = {'source_account_id':first['account_id'], 'target_account_id':second.json()['account_id'], 'amount':'10.00'}
    key = {**auth, 'Idempotency-Key':str(uuid4())}
    moved = client.post('/accounts/transfers', headers=key, json=body)
    assert moved.status_code == 200
    assert moved.json()['source_balance_after'] == '9990.00'
    assert client.post('/accounts/transfers', headers=key, json=body).json() == moved.json()
    assert client.post('/accounts/transfers', headers=key, json={**body,'amount':'11.00'}).status_code == 409
    enrolled = client.post('/auth/pin/devices', headers=auth, json={'name':'Telefon','password':PASSWORD,'pin':'482619'})
    assert enrolled.status_code == 201
    device = enrolled.json()
    login = {'device_id':device['device']['id'], 'device_secret':device['device_secret'], 'pin':'482619'}
    token = client.post('/auth/pin/login', json=login)
    assert token.status_code == 200
    pin_auth = {'Authorization':'Bearer '+token.json()['access_token']}
    assert client.get('/users/me', headers=pin_auth).status_code == 200
    for _ in range(5):
        assert client.post('/auth/pin/login', json={**login,'pin':'000000'}).status_code == 401
    assert client.post('/auth/pin/login', json=login).status_code == 401
    assert client.post('/auth/pin/reset', headers=auth, json={'password':PASSWORD}).status_code == 204
    assert client.post('/auth/pin/login', json=login).status_code == 401
    assert client.get('/users/me', headers=pin_auth).status_code == 401


def test_limits_isolation_rollback_and_new_fx(auth_client):
    from test_fx import FixedProvider
    from app.services.rates import get_rate_provider
    client, connection, _ = auth_client
    register(client)
    auth = headers(client)
    first = client.get('/accounts/me', headers=auth).json()['account_id']
    target = client.post('/accounts', headers=auth, json={'currency':'PLN','name':'Cel'}).json()['account_id']
    register(client, 'bob@example.com')
    bob = headers(client, 'bob@example.com')
    assert client.patch(f'/accounts/{target}', headers=bob, json={'name':'Obcy'}).status_code == 404
    assert client.patch(f'/accounts/{target}', headers=auth, json={'name':'Nowa'}).json()['name'] == 'Nowa'
    body = {'source_account_id':first,'target_account_id':target,'amount':'20000.00'}
    key = {**auth,'Idempotency-Key':str(uuid4())}
    assert client.post('/accounts/transfers',headers=key,json=body).status_code == 409
    body['amount']='10.00'
    with patch('app.services.accounts.TransferResponse.model_validate', side_effect=RuntimeError('failure')):
        with pytest.raises(RuntimeError):
            client.post('/accounts/transfers',headers=key,json=body)
    assert connection.execute(select(Account.balance).where(Account.id==first)).scalar_one() == 10000
    assert connection.execute(select(Transfer.id)).first() is None
    eur = client.post('/accounts',headers=auth,json={'currency':'EUR','name':'Euro'}).json()['account_id']
    client.app.dependency_overrides[get_rate_provider]=FixedProvider
    q = client.post('/fx/quotes',headers=auth,json={'source_account_id':first,'target_account_id':eur,'amount':'100.00'})
    assert q.status_code == 201
    result = client.post('/fx/exchanges',headers=key,json={'quote_id':q.json()['id']})
    assert result.status_code == 200
    assert result.json()['quote']['target_account_id']==eur
    for i in range(17):
        assert client.post('/accounts',headers=auth,json={'currency':'PLN','name':str(i)}).status_code == 201
    assert client.post('/accounts',headers=auth,json={'currency':'PLN','name':'Limit'}).status_code == 409


def test_pin_rotation_secrets_password_change_and_unknown(auth_client):
    client, connection, _ = auth_client
    register(client)
    auth=headers(client)
    data=client.post('/auth/pin/devices',headers=auth,json={'name':'Phone','password':PASSWORD,'pin':'482619'}).json()
    device_id=data['device']['id']
    body={'device_id':device_id,'device_secret':data['device_secret'],'pin':'482619'}
    assert client.post('/auth/pin/login',json={**body,'device_id':str(uuid4())}).status_code == 401
    assert client.post('/auth/pin/login',json={**body,'device_secret':'incorrect'}).status_code == 401
    row=connection.execute(select(DeviceBinding.secret_hash,DeviceBinding.pin_hash)).one()
    assert row.secret_hash != data['device_secret'] and row.pin_hash.startswith('$argon2id$')
    changed=client.put(f'/auth/pin/devices/{device_id}/pin',headers=auth,json={'password':PASSWORD,'pin':'193826'})
    assert changed.status_code == 200
    assert client.post('/auth/pin/login',json=body).status_code == 401
    body.update(device_secret=changed.json()['device_secret'],pin='193826')
    assert client.post('/auth/pin/login',json=body).status_code == 200
    status=client.get('/auth/pin/status',headers=auth)
    assert body['device_secret'] not in status.text and 'pin_hash' not in status.text
    invalid=client.post('/auth/pin/devices',headers=auth,json={'name':'Phone','password':PASSWORD,'pin':'abcdef'})
    assert invalid.status_code == 422 and PASSWORD not in invalid.text and 'abcdef' not in invalid.text
    connection.execute(text("UPDATE users SET password_hash='changed-hash'"))
    assert client.post('/auth/pin/login',json=body).status_code == 401
