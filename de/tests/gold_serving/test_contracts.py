"""The separate public/internal schemas agree with the approved DTOs."""
import json
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(params=['gold-serving-api-v1.openapi.yaml', 'gold-serving-internal-v1.openapi.yaml'])
def contract(request):
    return json.loads((ROOT / 'contracts' / request.param).read_text())


def validate(contract, name, value):
    document = dict(contract, **{'$ref': '#/components/schemas/' + name})
    jsonschema.Draft202012Validator(document).validate(value)


def test_all_references_resolve(contract):
    def walk(value):
        if isinstance(value, dict):
            if '$ref' in value:
                assert value['$ref'].split('/')[-1] in contract['components']['schemas']
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
    walk(contract)


def test_inactive_pressure_cannot_expose_active_thresholds(contract):
    inactive = dict(state='INACTIVE', reasonCode='PRESSURE_DEFINITION_UNAVAILABLE', version=None,
        digest=None, applicability=dict(status='UNKNOWN', digest=None, qualificationReference=None),
        occupancyWeightPct=None, stoppedRatioWeightPct=None, moderateThreshold=None, highThreshold=None,
        emptyPolicy=None, occupancyMethod=None)
    validate(contract, 'InactivePressureDefinition', inactive)
    with pytest.raises(jsonschema.ValidationError):
        validate(contract, 'InactivePressureDefinition', dict(inactive, highThreshold=25))


@pytest.mark.parametrize('high', [25, 20.4])
def test_active_definition_requires_identity_and_qualification(contract, high):
    active = dict(state='ACTIVE', reasonCode=None, version='traffic_pressure_e2_stage_a_v1', digest='a' * 64,
        applicability=dict(status='VERIFIED', digest='b' * 64, qualificationReference='fixture-reference'),
        occupancyWeightPct=80, stoppedRatioWeightPct=20, moderateThreshold=20, highThreshold=high,
        emptyPolicy='MEASURED_ZERO', occupancyMethod='e2_percent_v2')
    validate(contract, 'ActivePressureDefinition', active)
    with pytest.raises(jsonschema.ValidationError):
        validate(contract, 'ActivePressureDefinition', dict(active, digest=None))


def test_route_and_security_inventory(contract):
    paths = contract['paths']
    assert all(path in paths for path in ('/runs', '/runs/{runKey}', '/publication', '/overview', '/intersections/{intersectionId}'))
    assert '304' in paths['/publication']['get']['responses']
    assert contract['security']
