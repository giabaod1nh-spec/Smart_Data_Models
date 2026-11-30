from types import SimpleNamespace
import pytest
from de.gold_serving.privileges import TABLES,verify_read_only
from de.gold_serving.errors import ServingError

DB='stage_a_probe_'+'0'*16


class Client:
    def __init__(self,grants): self.grants=grants
    def query(self,sql):
        assert sql=='SHOW GRANTS'
        return SimpleNamespace(result_rows=[(g,) for g in self.grants])


def test_explicit_select_grants_are_required():
    grants=[f'GRANT SELECT ON {DB}.{table} TO stage_b_reader' for table in TABLES]
    verify_read_only(Client(grants+['GRANT USAGE ON *.* TO stage_b_reader']),DB)


@pytest.mark.parametrize('grant',[
    'GRANT ALL ON *.* TO stage_b_reader',
    f'GRANT SELECT, INSERT ON {DB}.* TO stage_b_reader',
    f'GRANT SELECT ON {DB}.* TO stage_b_reader',
    'GRANT read_only_role TO stage_b_reader',
    f'GRANT SELECT ON {DB}.gold_v1_network_window TO stage_b_reader WITH GRANT OPTION',
    'GRANT SELECT ON unrelated.table TO stage_b_reader',
])
def test_broad_write_inherited_or_delegable_privileges_fail_closed(grant):
    with pytest.raises(ServingError):
        verify_read_only(Client([grant]),DB)
