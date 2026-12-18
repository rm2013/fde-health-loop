"""C-CDA-ish clinical summary export for a routing decision.

The C-CDA (Consolidated Clinical Document Architecture) family - CCD, consult
notes, discharge summaries - is how clinical documents travel between EHRs,
HIEs, and payers, and it is still the format attached to most prior-auth and
chart-review packets. This module renders a minimal CCD-shaped XML document
from the same RoutingDecision the FHIR and X12 builders consume.

"C-ish": the document carries the real header shape (realmCode, typeId, CCD
templateId, id, code 34133-9, effectiveTime, recordTarget, author, custodian)
and two structured sections (Problem List 11450-4, Plan of Care 18776-5), but
it is not certified against the 2015 Edition C-CDA conformance suite. No PHI:
the patient is the synthetic example.
"""

from __future__ import annotations

import hashlib
from typing import Any
from xml.sax.saxutils import escape

from .routing import RoutingDecision

OID_ROOT = "2.16.840.1.113883.19.5.99999.2"
LOINC = "2.16.840.1.113883.6.1"
ICD10 = "2.16.840.1.113883.6.90"
SNOMED = "2.16.840.1.113883.6.96"
HL7_ROLE = "2.16.840.1.113883.5.111"
STATUS_CODES = {
    "ACTIVE_CONFIRMED": ("active", "Active"),
    "TRANSIENT_RESOLVED": ("resolved", "Resolved"),
    "HISTORICAL_INACTIVE": ("resolved", "Historical"),
    "CONFLICTING": ("active", "Conflicting documentation"),
    "INDETERMINATE": ("active", "Indeterminate"),
}


def _attr(value: Any) -> str:
    return escape(str(value), {'"': "&quot;"})


def _text(value: Any) -> str:
    return escape(str(value))


def _digest(decision: RoutingDecision, kind: str) -> str:
    return hashlib.sha256(f"{decision.case_id}|{decision.code}|{kind}".encode()).hexdigest()[:12]


def _heading(value: str) -> str:
    return value.upper()


def clinical_document(
    decision: RoutingDecision,
    *,
    patient_id: str = "example",
    patient_given: str = "John",
    patient_family: str = "Doe",
) -> str:
    """Render one CCD-shaped summary as an XML string."""
    stamp = decision.as_of.replace("-", "")
    doc_id = _digest(decision, "document")
    status_code, status_display = STATUS_CODES.get(decision.state, ("active", decision.state))
    title = f"Health-loop summary: {decision.code} {decision.code_display}".strip()

    problem_value = (
        f'<value xsi:type="CD" code="{_attr(decision.code)}" codeSystem="{ICD10}" '
        f'codeSystemName="ICD-10-CM" displayName="{_attr(decision.code_display or decision.code)}"/>'
    )
    plan_loinc = decision.followup.get("loinc")
    plan_code = (
        f'<code code="{_attr(plan_loinc)}" codeSystem="{LOINC}" displayName="{_attr(decision.followup["label"])}"/>'
        if plan_loinc
        else f'<code nullFlavor="NP" displayName="{_attr(decision.followup["label"])}"/>'
    )

    problem_narrative = (
        f"<paragraph>{_text(decision.code)} {_text(decision.code_display)} - "
        f"status: {_text(status_display)} (verdict {_text(decision.verdict)}).</paragraph>"
    )
    plan_narrative = (
        f"<paragraph>{_text(decision.followup['label'])} due by "
        f"{_text(decision.followup['due'])}. Disposition: {_text(decision.disposition)}.</paragraph>"
    )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ClinicalDocument xmlns="urn:hl7-org:v3" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <realmCode code="US"/>
  <typeId root="2.16.840.1.113883.1.3" extension="POCD_HD000040"/>
  <templateId root="2.16.840.1.113883.10.20.22.1.2"/>
  <id root="{OID_ROOT}" extension="{doc_id}"/>
  <code code="34133-9" codeSystem="{LOINC}" displayName="Summarization of Episode Note"/>
  <title>{_text(title)}</title>
  <effectiveTime value="{stamp}"/>
  <confidentialityCode code="N" codeSystem="2.16.840.1.113883.5.25"/>
  <languageCode code="en-US"/>
  <recordTarget>
    <patientRole>
      <id root="{OID_ROOT}" extension="{_attr(patient_id)}"/>
      <patient>
        <name><given>{_text(patient_given)}</given><family>{_text(patient_family)}</family></name>
      </patient>
    </patientRole>
  </recordTarget>
  <author>
    <time value="{stamp}"/>
    <assignedAuthor>
      <id root="{OID_ROOT}" extension="author-{doc_id}"/>
      <representedOrganization><name>Health-loop adjudication engine</name></representedOrganization>
    </assignedAuthor>
  </author>
  <custodian>
    <assignedCustodian>
      <representedCustodianOrganization>
        <id root="{OID_ROOT}" extension="custodian"/>
        <name>Health-loop adjudication engine</name>
      </representedCustodianOrganization>
    </assignedCustodian>
  </custodian>
  <component>
    <structuredBody>
      <component>
        <section>
          <templateId root="2.16.840.1.113883.10.20.22.2.5.1"/>
          <code code="11450-4" codeSystem="{LOINC}" displayName="Problem List"/>
          <title>Problem List</title>
          <text>{problem_narrative}</text>
          <entry>
            <act classCode="ACT" moodCode="EVN">
              <templateId root="2.16.840.1.113883.10.20.22.4.3"/>
              <statusCode code="completed"/>
              <entryRelationship typeCode="SUBJ">
                <observation classCode="OBS" moodCode="EVN">
                  <templateId root="2.16.840.1.113883.10.20.22.4.4"/>
                  <code code="55607006" codeSystem="{SNOMED}" displayName="Problem"/>
                  <statusCode code="completed"/>
                  <effectiveTime value="{stamp}"/>
                  {problem_value}
                </observation>
              </entryRelationship>
            </act>
          </entry>
        </section>
      </component>
      <component>
        <section>
          <templateId root="2.16.840.1.113883.10.20.22.2.10"/>
          <code code="18776-5" codeSystem="{LOINC}" displayName="Plan of Care"/>
          <title>Plan of Care</title>
          <text>{plan_narrative}</text>
          <entry>
            <act classCode="ACT" moodCode="INT">
              <templateId root="2.16.840.1.113883.10.20.22.4.20"/>
              <code nullFlavor="NP" displayName="{_attr(decision.followup['label'])}"/>
              <statusCode code="{status_code}"/>
              <effectiveTime>
                <low value="{stamp}"/>
                <high value="{decision.followup['due'].replace('-', '')}"/>
              </effectiveTime>
              <entryRelationship typeCode="COMP">
                <observation classCode="OBS" moodCode="RQO">
                  {plan_code}
                  <statusCode code="active"/>
                </observation>
              </entryRelationship>
            </act>
          </entry>
        </section>
      </component>
    </structuredBody>
  </component>
</ClinicalDocument>"""
