"""Conservative direct-grant check for the isolated SELECT-only account.

Role inheritance or broad grants are deliberately not inferred. Provision the
three explicit SELECT grants for this service account during operator setup.
The installed server must still be verified by B-05.
"""
import re

from de.gold_serving.errors import ServingError

TABLES={'gold_v1_direction_window','gold_v1_intersection_window','gold_v1_network_window'}


def verify_read_only(client,database):
    grants=client.query('SHOW GRANTS').result_rows
    if not grants or len(grants)>8:
        raise ServingError(503,'GOLD_NOT_READY','Read-only grants cannot be established.')
    selected=set()
    for row in grants:
        if len(row)!=1 or not isinstance(row[0],str) or len(row[0])>4096:
            raise ServingError(503,'GOLD_NOT_READY','Read-only grants cannot be established.')
        grant=row[0]
        if 'WITH GRANT OPTION' in grant or 'WITH ADMIN OPTION' in grant:
            raise ServingError(503,'GOLD_NOT_READY','Service credentials must be SELECT-only.')
        match=re.fullmatch(r'GRANT (SELECT|USAGE) ON (.+) TO .+',grant)
        if not match:
            raise ServingError(503,'GOLD_NOT_READY','Service credentials must use explicit SELECT grants.')
        privilege,scopes=match.groups()
        if privilege=='USAGE' and scopes=='*.*':
            continue
        if privilege!='SELECT':
            raise ServingError(503,'GOLD_NOT_READY','Service credentials must be SELECT-only.')
        for scope in scopes.split(','):
            pieces=[piece.strip().strip('`"') for piece in scope.strip().split('.')]
            if len(pieces)!=2 or pieces[0]!=database or pieces[1] not in TABLES:
                raise ServingError(503,'GOLD_NOT_READY','Service credentials exceed the configured Gold table scope.')
            selected.add(pieces[1])
    if selected!=TABLES:
        raise ServingError(503,'GOLD_NOT_READY','The three Gold SELECT grants are required.')
