"""Generate a realistic, messy synthetic CRM dataset for the Contact Profile Agent.

Includes:
- 4 internal teammates (users)
- 3 target contacts with uneven history depth (deep, medium, sparse)
- Background noise emails (newsletters, SaaS alerts, internal standups, other prospects)
- Multi-mailbox copies (same rfcMessageId delivered to multiple teammates)
- Noisy email bodies ([EXTERNAL] banners, confidentiality footers, nested reply chains,
  mobile signatures, calendar invites, OOO replies)
- Multi-speaker meeting transcripts with unverified speaker labels
- Teammate notes & corrections (NOTE, FEEDBACK, private notes, stale rumors)
- Staged simulatedLiveEvents (add/update/delete notes, emails, transcripts, noise)
"""

import json
from pathlib import Path
from typing import Any


DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent / "synthetic_crm.json"


def build_synthetic_dataset() -> dict[str, Any]:
    """Construct the complete synthetic CRM dataset dictionary."""
    users = [
        {
            "id": "usr_sarah",
            "name": "Sarah Gupta",
            "email": "sarah.gupta@pulsecloud.io",
            "role": "Account Executive",
        },
        {
            "id": "usr_manoj",
            "name": "Manoj Rao",
            "email": "manoj.rao@pulsecloud.io",
            "role": "Solutions Architect",
        },
        {
            "id": "usr_priya",
            "name": "Priya Patel",
            "email": "priya.patel@pulsecloud.io",
            "role": "Customer Success Manager",
        },
        {
            "id": "usr_david",
            "name": "David Kim",
            "email": "david.kim@pulsecloud.io",
            "role": "VP of Sales",
        },
    ]

    contacts = [
        {
            "id": "cnt_elena",
            "name": "Elena Rostova",
            "email": "elena.rostova@finscale.io",
            "company": "FinScale",
            "title": "VP of Platform Engineering",
            "phone": "+1-415-555-0148",
        },
        {
            "id": "cnt_liam",
            "name": "Liam O'Connor",
            "email": "liam@veridianhealth.com",
            "company": "Veridian Health",
            "title": "Head of Clinical Data",
            "phone": "+1-617-555-0192",
        },
        {
            "id": "cnt_maya",
            "name": "Maya Lin",
            "email": "maya.lin@orbitrobotics.ai",
            "company": "Orbit Robotics",
            "title": "Director of Operations",
            "phone": "",
        },
    ]

    footer_finscale = (
        "\n\n--\n"
        "CONFIDENTIALITY NOTICE: This e-mail message, including any attachments, "
        "is for the sole use of the intended recipient(s) and may contain confidential "
        "and privileged information. Any unauthorized review, use, disclosure or "
        "distribution is prohibited. FinScale Financial Technologies Inc."
    )

    footer_pulse = (
        "\n\nBest,\nSarah Jenkins | Enterprise AE, PulseCloud\n"
        "Book time on my calendar: https://cal.pulsecloud.io/sarah"
    )

    # Note: eml_elena_2a and eml_elena_2b intentionally share the SAME rfcMessageId
    # to test multi-mailbox copy deduplication during ingestion.
    emails = [
        # --- ELENA ROSTOVA (Deep history: Sept - Dec 2026) ---
        {
            "id": "eml_elena_1",
            "threadId": "thr_elena_ci",
            "rfcMessageId": "<msg-elena-001@finscale.io>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_1001",
            "fromEmail": "elena.rostova@finscale.io",
            "fromName": "Elena Rostova",
            "toEmails": ["sarah.jenkins@pulsecloud.io"],
            "ccEmails": [],
            "subject": "Re: PulseCloud Platform Evaluation - Q4 Roadmap",
            "sentAt": "2026-09-14T16:20:00Z",
            "snippet": "Right now our top priority is migrating off legacy Jenkins...",
            "bodyText": (
                "[EXTERNAL] Caution: This email originated from outside PulseCloud.\n\n"
                "Hi Sarah,\n\n"
                "Right now our top priority for Q4 is migrating our 40 microservices off legacy Jenkins "
                "onto GitHub Actions with unified deployment observability. My platform team of 18 engineers "
                "is spending too many hours babysitting flaky build agents.\n\n"
                "Also, please send technical architecture docs ahead of any call — I prefer reading specs "
                "before hopping on Zoom.\n\n"
                "Thanks,\nElena"
                + footer_finscale
                + "\n\nOn Mon, Sep 14, 2026 at 8:15 AM Sarah Jenkins <sarah.jenkins@pulsecloud.io> wrote:\n"
                "> Hi Elena,\n"
                "> Great connecting last week. What are your main platform goals for Q4?\n"
                "> Best, Sarah"
            ),
            "isInbound": True,
            "attachments": [],
        },
        {
            "id": "eml_elena_2a",
            "threadId": "thr_elena_security",
            "rfcMessageId": "<msg-elena-002@finscale.io>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_1002",
            "fromEmail": "elena.rostova@finscale.io",
            "fromName": "Elena Rostova",
            "toEmails": [
                "sarah.gupta@pulsecloud.io",
                "manoj.rao@pulsecloud.io",
            ],
            "ccEmails": ["rachel.wu@finscale.io"],
            "subject": "Priority shift: SOC2 Type II audit & VPC runners",
            "sentAt": "2026-10-22T18:05:00Z",
            "snippet": "Quick update: our board moved up our enterprise tier launch...",
            "bodyText": (
                "[EXTERNAL] Do not click links unless you recognize the sender.\n\n"
                "Hi Sarah and Manoj  ,\n\n"
                "Quick update from our exec sync: our board moved up our enterprise banking launch to Q1, "
                "so SOC2 Type II compliance and immutable audit logs have jumped ahead of raw build speed "
                "as our #1 priority.\n\n"
                "Because of regulated customer data, we must keep build execution inside our own AWS VPC "
                "runners — SaaS-hosted multi-tenant runners are a non-starter for our CISO (Rachel, CC'd). "
                "Can PulseCloud support self-hosted VPC agents without manual patching headaches?\n\n"
                "Sent from my iPhone"
                + footer_finscale
            ),
            "isInbound": True,
            "attachments": ["finscale_security_checklist_v2.pdf"],
        },
        {
            # Duplicate mailbox delivery of <msg-elena-002@finscale.io> in Marcus's inbox!
            "id": "eml_elena_2b",
            "threadId": "thr_elena_security",
            "rfcMessageId": "<msg-elena-002@finscale.io>",
            "mailboxUserId": "usr_marcus",
            "gmailId": "gm_m_2002",
            "fromEmail": "elena.rostova@finscale.io",
            "fromName": "Elena Rostova",
            "toEmails": [
                "sarah.gupta@pulsecloud.io",
                "manoj.rao@pulsecloud.io",
            ],
            "ccEmails": ["rachel.wu@finscale.io"],
            "subject": "Priority shift: SOC2 Type II audit & VPC runners",
            "sentAt": "2026-10-22T18:05:00Z",
            "snippet": "Quick update: our board moved up our enterprise tier launch...",
            "bodyText": (
                "[EXTERNAL] Do not click links unless you recognize the sender.\n\n"
                "Hi Sarah and Manoj  ,\n\n"
                "Quick update from our exec sync: our board moved up our enterprise banking launch to Q1, "
                "so SOC2 Type II compliance and immutable audit logs have jumped ahead of raw build speed "
                "as our #1 priority.\n\n"
                "Because of regulated customer data, we must keep build execution inside our own AWS VPC "
                "runners — SaaS-hosted multi-tenant runners are a non-starter for our CISO (Rachel, CC'd). "
                "Can PulseCloud support self-hosted VPC agents without manual patching headaches?\n\n"
                "Sent from my iPhone"
                + footer_finscale
            ),
            "isInbound": True,
            "attachments": ["finscale_security_checklist_v2.pdf"],
        },
        {
            "id": "eml_elena_3",
            "threadId": "thr_elena_security",
            "rfcMessageId": "<msg-marcus-003@pulsecloud.io>",
            "mailboxUserId": "usr_manoj",
            "gmailId": "gm_m_2003",
            "fromEmail": "manoj.rao@pulsecloud.io",
            "fromName": "Manoj Rao",
            "toEmails": ["elena.rostova@finscale.io"],
            "ccEmails": ["sarah.gupta@pulsecloud.io", "rachel.wu@finscale.io"],
            "subject": "Re: Priority shift: SOC2 Type II audit & VPC runners",
            "sentAt": "2026-10-23T14:10:00Z",
            "snippet": "Yes — attached is our Terraform module for auto-updating VPC agents...",
            "bodyText": (
                "Hi Elena,\n\n"
                "Yes — attached is our Terraform module for auto-updating VPC agents with zero manual SSH patching. "
                "Let's walk through it in next week's architecture review.\n\n"
                "Best,\nManoj\n\n"
                "-----Original Message-----\n"
                "From: Elena Rostova <elena.rostova@finscale.io>\n"
                "Sent: Thursday, October 22, 2026 6:05 PM\n"
                "Subject: Priority shift: SOC2 Type II audit & VPC runners\n"
                "> Quick update from our exec sync: our board moved up our enterprise banking launch..."
            ),
            "isInbound": False,
            "attachments": ["pulsecloud_vpc_terraform.md"],
        },
        {
            # Thread where Elena is only CC'd; her CISO writes about timeline risk
            "id": "eml_elena_4",
            "threadId": "thr_elena_security",
            "rfcMessageId": "<msg-rachel-004@finscale.io>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_1004",
            "fromEmail": "rachel.wu@finscale.io",
            "fromName": "Rachel Wu",
            "toEmails": ["manoj.rao@pulsecloud.io"],
            "ccEmails": ["elena.rostova@finscale.io", "sarah.gupta@pulsecloud.io"],
            "subject": "Re: Priority shift: SOC2 Type II audit & VPC runners",
            "sentAt": "2026-11-05T19:30:00Z",
            "snippet": "From Infosec side, our biggest blocker is SSO SCIM provisioning...",
            "bodyText": (
                "[EXTERNAL]\n\n"
                "Marcus — From the Infosec side, our biggest blocker before signing off is Okta SCIM "
                "group-sync and 7-year audit log retention. Also, Elena is out at KubeCon next week "
                "so security sign-off falls on my desk until Nov 16.\n\n"
                "Rachel Wu\nCISO, FinScale"
                + footer_finscale
            ),
            "isInbound": True,
            "attachments": [],
        },
        {
            # Calendar invite / automated noise linked to Elena's thread
            "id": "eml_elena_cal",
            "threadId": "thr_elena_cal",
            "rfcMessageId": "<cal-elena-005@finscale.io>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_1005",
            "fromEmail": "calendar-notification@google.com",
            "fromName": "Google Calendar",
            "toEmails": ["sarah.gupta@pulsecloud.io"],
            "ccEmails": [],
            "subject": "Accepted: FinScale Architecture Deep Dive @ Tue Nov 17, 2026 10am",
            "sentAt": "2026-11-10T11:00:00Z",
            "snippet": "Elena Rostova has accepted this invitation.",
            "bodyText": (
                "Elena Rostova has accepted this invitation.\n"
                "When: Tue Nov 17, 2026 10:00 AM - 10:45 AM PST\n"
                "Video call: https://meet.google.com/abc-defg-hij\n"
                "BEGIN:VCALENDAR\nVERSION:2.0\nMETHOD:REPLY\nEND:VCALENDAR"
            ),
            "isInbound": True,
            "attachments": [],
        },
        {
            "id": "eml_elena_6",
            "threadId": "thr_elena_commercial",
            "rfcMessageId": "<msg-elena-006@finscale.io>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_1006",
            "fromEmail": "elena.rostova@finscale.io",
            "fromName": "Elena Rostova",
            "toEmails": ["sarah.gupta@pulsecloud.io"],
            "ccEmails": ["manoj.rao@pulsecloud.io"],
            "subject": "Re: Commercial Proposal & Pilot Scope",
            "sentAt": "2026-11-24T17:45:00Z",
            "snippet": "Thanks for keeping the proposal to two pages. One concern on pricing...",
            "bodyText": (
                "[EXTERNAL]\n\n"
                "Sarah,\n\n"
                "Thanks for keeping the proposal to two pages — super easy to review with my team. "
                "One big concern: your per-seat pricing tier penalizes occasional reviewers in QA and Compliance. "
                "We need usage-based pricing or free read-only audit seats, otherwise CFO approval will stall.\n\n"
                "Best,\nElena"
                + footer_finscale
                + "\n\nOn Tue, Nov 24, 2026 at 9:00 AM Sarah Gupta wrote:\n"
                "> Hi Elena, attached is our two-page commercial proposal..."
            ),
            "isInbound": True,
            "attachments": [],
        },

        # --- LIAM O'CONNOR (Medium history: Oct - Dec 2026) ---
        {
            "id": "eml_liam_1",
            "threadId": "thr_liam_intro",
            "rfcMessageId": "<msg-liam-001@veridianhealth.com>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_3001",
            "fromEmail": "liam@veridianhealth.com",
            "fromName": "Liam O'Connor",
            "toEmails": ["sarah.gupta@pulsecloud.io"],
            "ccEmails": ["priya.patel@pulsecloud.io"],
            "subject": "Clinical data pipeline reliability & HIPAA needs",
            "sentAt": "2026-10-18T15:10:00Z",
            "snippet": "Hi Sarah, we process nightly HL7/FHIR feeds for 14 hospitals...",
            "bodyText": (
                "[EXTERNAL]\n\n"
                "Hi Sarah,\n\n"
                "We process nightly HL7/FHIR feeds for 14 partner hospitals, and our current Airflow setup "
                "drops schema-drift alerts silently. As Head of Clinical Data, I report to our Chief Medical Officer "
                "and need deterministic lineage plus a signed HIPAA BAA before any pilot.\n\n"
                "Quick logistical note: please send concise bullet points by email rather than cold-calling my cell. "
                "I'm flying to Chicago tomorrow for a two-day hospital partner summit and my flight got delayed at O'Hare, "
                "so I'll read everything on Thursday.\n\n"
                "Liam O'Connor\nHead of Clinical Data, Veridian Health\n"
                "Sent from my iPhone"
            ),
            "isInbound": True,
            "attachments": [],
        },
        {
            "id": "eml_liam_2",
            "threadId": "thr_liam_intro",
            "rfcMessageId": "<msg-liam-002@veridianhealth.com>",
            "mailboxUserId": "usr_priya",
            "gmailId": "gm_p_3002",
            "fromEmail": "liam@veridianhealth.com",
            "fromName": "Liam O'Connor",
            "toEmails": ["priya.patel@pulsecloud.io", "sarah.gupta@pulsecloud.io"],
            "ccEmails": [],
            "subject": "Re: Clinical data pipeline reliability & HIPAA needs",
            "sentAt": "2026-11-12T20:00:00Z",
            "snippet": "Loved the sandbox demo. Running 16 miles Saturday for Boston Marathon prep...",
            "bodyText": (
                "[EXTERNAL]\n\n"
                "Priya and Sarah,\n\n"
                "Loved the sandbox demo today. If we can cut pipeline triage time in half before Q1 hospital onboarding, "
                "I have budget carved out under clinical operations.\n\n"
                "Off-topic: thanks for the Boston Marathon training tips, Priya! Running 16 miles along the Charles "
                "this Saturday morning to stay on pace for April.\n\n"
                "Best,\nLiam"
                + footer_pulse
            ),
            "isInbound": True,
            "attachments": [],
        },
        {
            # OOO auto-reply from Liam
            "id": "eml_liam_ooo",
            "threadId": "thr_liam_ooo",
            "rfcMessageId": "<ooo-liam-003@veridianhealth.com>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_3003",
            "fromEmail": "liam@veridianhealth.com",
            "fromName": "Liam O'Connor",
            "toEmails": ["sarah.gupta@pulsecloud.io"],
            "ccEmails": [],
            "subject": "Automatic reply: Following up on BAA draft",
            "sentAt": "2026-11-26T12:00:00Z",
            "snippet": "I am out of office for Thanksgiving through Nov 30 with limited email access.",
            "bodyText": (
                "I am out of office for Thanksgiving through Nov 30 with limited email access. "
                "For urgent clinical pipeline incidents, please page data-oncall@veridianhealth.com."
            ),
            "isInbound": True,
            "attachments": [],
        },

        # --- MAYA LIN (Sparse/New contact: Dec 2026) ---
        {
            "id": "eml_maya_1",
            "threadId": "thr_maya_intro",
            "rfcMessageId": "<msg-maya-001@orbitrobotics.ai>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_4001",
            "fromEmail": "maya.lin@orbitrobotics.ai",
            "fromName": "Maya Lin",
            "toEmails": ["sarah.gupta@pulsecloud.io"],
            "ccEmails": [],
            "subject": "Sandbox request from re:Invent chat",
            "sentAt": "2026-12-08T19:15:00Z",
            "snippet": "Hi Sarah, great meeting you briefly at the booth...",
            "bodyText": (
                "[EXTERNAL]\n\n"
                "Hi Sarah,\n\n"
                "Great meeting you briefly at the re:Invent booth. Could you spin up a trial sandbox for "
                "Orbit Robotics so my ops engineering lead can test telemetry ingestion next week?\n\n"
                "Thanks,\nMaya Lin\nDirector of Operations, Orbit Robotics\n"
                "CONFIDENTIALITY: This email and any files transmitted with it are confidential."
            ),
            "isInbound": True,
            "attachments": [],
        },

        # --- BACKGROUND MAILBOX NOISE (Not linked to any of our 3 target contacts) ---
        {
            "id": "eml_noise_1",
            "threadId": "thr_internal_standup",
            "rfcMessageId": "<noise-001@pulsecloud.io>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_9001",
            "fromEmail": "david.kim@pulsecloud.io",
            "fromName": "David Kim",
            "toEmails": ["sarah.gupta@pulsecloud.io", "manoj.rao@pulsecloud.io"],
            "ccEmails": [],
            "subject": "Monday Pipeline Review & Forecast Call",
            "sentAt": "2026-11-30T14:00:00Z",
            "snippet": "Team, please update CRM stages before 2pm...",
            "bodyText": "Team, please update all Q4 commit stages in the CRM before our 2pm forecast call.",
            "isInbound": False,
            "attachments": [],
        },
        {
            "id": "eml_noise_2",
            "threadId": "thr_saas_alert",
            "rfcMessageId": "<noise-002@aws-billing.example.com>",
            "mailboxUserId": "usr_manoj",
            "gmailId": "gm_m_9002",
            "fromEmail": "noreply@aws-billing.example.com",
            "fromName": "AWS Billing",
            "toEmails": ["manoj.rao@pulsecloud.io"],
            "ccEmails": [],
            "subject": "Your November AWS Invoice is Ready",
            "sentAt": "2026-12-01T08:00:00Z",
            "snippet": "Total amount due: $4,182.19...",
            "bodyText": "Automated notice: Your monthly AWS invoice for demo environments is $4,182.19.",
            "isInbound": True,
            "attachments": [],
        },
        {
            "id": "eml_noise_3",
            "threadId": "thr_other_prospect",
            "rfcMessageId": "<noise-003@zenithretail.com>",
            "mailboxUserId": "usr_sarah",
            "gmailId": "gm_s_9003",
            "fromEmail": "jordan.blake@zenithretail.com",
            "fromName": "Jordan Blake",
            "toEmails": ["sarah.gupta@pulsecloud.io"],
            "ccEmails": [],
            "subject": "Zenith Retail Q1 Renewal",
            "sentAt": "2026-12-03T16:40:00Z",
            "snippet": "Hi Sarah, we want to add 50 retail store seats...",
            "bodyText": "Hi Sarah, Zenith Retail wants to add 50 retail store seats in January.",
            "isInbound": True,
            "attachments": [],
        },
    ]

    email_mailboxes = [
        {"emailId": "eml_elena_1", "userId": "usr_sarah", "gmailId": "gm_s_1001"},
        {"emailId": "eml_elena_2a", "userId": "usr_sarah", "gmailId": "gm_s_1002"},
        {"emailId": "eml_elena_2b", "userId": "usr_manoj", "gmailId": "gm_m_2002"},
        {"emailId": "eml_elena_3", "userId": "usr_manoj", "gmailId": "gm_m_2003"},
        {"emailId": "eml_elena_3", "userId": "usr_sarah", "gmailId": "gm_s_1003"},
        {"emailId": "eml_elena_4", "userId": "usr_sarah", "gmailId": "gm_s_1004"},
        {"emailId": "eml_elena_cal", "userId": "usr_sarah", "gmailId": "gm_s_1005"},
        {"emailId": "eml_elena_6", "userId": "usr_sarah", "gmailId": "gm_s_1006"},
        {"emailId": "eml_elena_6", "userId": "usr_manoj", "gmailId": "gm_m_2006"},
        {"emailId": "eml_liam_1", "userId": "usr_sarah", "gmailId": "gm_s_3001"},
        {"emailId": "eml_liam_1",("userId"):("usr_priya"),("gmailId"):("gm_p_3001")},
        {"emailId":("eml_liam_2"),("userId"):("usr_priya"),("gmailId"):("gm_p_3002")},
        {"emailId":("eml_liam_2"),("userId"):("usr_sarah"),("gmailId"):("gm_s_3002")},
        {"emailId": "eml_liam_ooo", "userId": "usr_sarah", "gmailId": "gm_s_3003"},
        {"emailId": "eml_maya_1", "userId": "usr_sarah", "gmailId": "gm_s_4001"},
        {"emailId": "eml_noise_1", "userId": "usr_sarah", "gmailId": "gm_s_9001"},
        {"emailId": "eml_noise_2", "userId": "usr_manoj", "gmailId": "gm_m_9002"},
        {"emailId": "eml_noise_3", "userId": "usr_sarah", "gmailId": "gm_s_9003"},
    ]

    contact_email_links = [
        {"contactId": "cnt_elena", "emailId": "eml_elena_1"},
        {"contactId": "cnt_elena", "emailId": "eml_elena_2a"},
        {"contactId": "cnt_elena", "emailId": "eml_elena_2b"},
        {"contactId": "cnt_elena", "emailId": "eml_elena_3"},
        {"contactId": "cnt_elena", "emailId": "eml_elena_4"},
        {"contactId": "cnt_elena", "emailId": "eml_elena_cal"},
        {"contactId": "cnt_elena", "emailId": "eml_elena_6"},
        {"contactId": "cnt_liam", "emailId": "eml_liam_1"},
        {"contactId": "cnt_liam", "emailId": "eml_liam_2"},
        {"contactId": "cnt_liam", "emailId": "eml_liam_ooo"},
        {"contactId": "cnt_maya", "emailId": "eml_maya_1"},
    ]

    meetings = [
        {
            "id": "mtg_elena_1",
            "contactId": "cnt_elena",
            "title": "FinScale Architecture & Security Deep Dive",
            "startedAt": "2026-11-17T18:00:00Z",
            "attendees": [
                "Elena Rostova (FinScale)",
                "Rachel Wu (FinScale CISO)",
                "Marcus Vance (PulseCloud)",
                "Sarah Jenkins (PulseCloud)",
            ],
            "ownerUserIds": ["usr_sarah", "usr_manoj"],
        },
        {
            "id": "mtg_liam_1",
            "contactId": "cnt_liam",
            "title": "Veridian Clinical Pipeline Discovery & Sandbox Demo",
            "startedAt": "2026-11-12T16:00:00Z",
            "attendees": [
                "Liam O'Connor (Veridian Health)",
                "Priya Patel (PulseCloud)",
                "Sarah Jenkins (PulseCloud)",
            ],
            "ownerUserIds": ["usr_sarah", "usr_priya"],
        },
    ]

    meeting_transcripts = [
        # Elena meeting: mixes verified user IDs and unverified speaker labels!
        {
            "id": "tr_elena_1_1",
            "meetingId": "mtg_elena_1",
            "ordinal": 1,
            "participantId": "part_s1",
            "speakerName": "Sarah Jenkins",
            "speakerUserId": "usr_sarah",
            "text": "Thanks everyone for joining. Let's walk through the VPC agent Terraform setup and audit log exports.",
            "startTime": "00:00:12",
            "endTime": "00:00:24",
        },
        {
            "id": "tr_elena_1_2",
            "meetingId": "mtg_elena_1",
            "ordinal": 2,
            "participantId": "part_e1",
            "speakerName": "Elena R.",
            "speakerUserId": None,
            "text": "Before we dive into Terraform, I want to be direct: my engineering managers are burned out from our failed Datadog rollout last year. We need clear 30-day milestone gates, not a big-bang migration.",
            "startTime": "00:00:25",
            "endTime": "00:00:46",
        },
        {
            "id": "tr_elena_1_3",
            "meetingId": "mtg_elena_1",
            "ordinal": 3,
            "participantId": "part_m1",
            "speakerName": "Marcus",
            "speakerUserId": "usr_manoj",
            "text": "Makes complete sense. We can start with 3 non-critical services in staging for week one and auto-push immutable logs to your S3 bucket.",
            "startTime": "00:00:48",
            "endTime": "00:01:02",
        },
        {
            "id": "tr_elena_1_4",
            "meetingId": "mtg_elena_1",
            "ordinal": 4,
            "participantId": "part_unk2",
            "speakerName": "ConfRoom-3B",
            "speakerUserId": None,
            "text": "What happens if our security team freezes third-party SaaS procurement in December? Could we push the commercial contract to January while running the staging pilot?",
            "startTime": "00:01:05",
            "endTime": "00:01:22",
        },
        {
            "id": "tr_elena_1_5",
            "meetingId": "mtg_elena_1",
            "ordinal": 5,
            "participantId": "part_e1",
            "speakerName": "Elena R.",
            "speakerUserId": None,
            "text": "Also, I personally handle all technical sign-off, while Rachel owns Infosec approval and our CFO David Miller holds final budget signature.",
            "startTime": "00:01:25",
            "endTime": "00:01:40",
        },
        # Liam meeting
        {
            "id": "tr_liam_1_1",
            "meetingId": "mtg_liam_1",
            "ordinal": 1,
            "participantId": "part_p1",
            "speakerName": "Priya Patel",
            "speakerUserId": "usr_priya",
            "text": "Liam, thanks for walking us through your HL7 ingestion bottlenecks. How are schema breaks affecting your hospital SLAs?",
            "startTime": "00:01:10",
            "endTime": "00:01:24",
        },
        {
            "id": "tr_liam_1_2",
            "meetingId": "mtg_liam_1",
            "ordinal": 2,
            "participantId": "part_l1",
            "speakerName": "Liam",
            "speakerUserId": None,
            "text": "Every time a clinic adds a custom column without warning, three downstream dashboards break and I get pulled into weekend escalations. My #1 goal is automated schema contracts with Slack alerts.",
            "startTime": "00:01:25",
            "endTime": "00:01:48",
        },
        {
            "id": "tr_liam_1_3",
            "meetingId": "mtg_liam_1",
            "ordinal": 3,
            "participantId": "part_unk1",
            "speakerName": "Speaker 2",
            "speakerUserId": None,
            "text": "We also might expand to 6 more clinics in Q2, though the legal team still hasn't finalized our internal data governance policy.",
            "startTime": "00:01:50",
            "endTime": "00:02:04",
        },
    ]

    contact_insights = [
        # Stale/speculative note on Elena (to be contradicted by email + FEEDBACK, and one note deleted later)
        {
            "id": "ins_elena_1",
            "contactId": "cnt_elena",
            "userId": "usr_sarah",
            "authorName": "Sarah Jenkins",
            "kind": "NOTE",
            "text": "Heard from an old colleague that Elena hates anything self-hosted and only wants pure SaaS tools.",
            "isPrivate": False,
            "createdAt": "2026-09-16T10:00:00Z",
        },
        {
            "id": "ins_elena_feedback",
            "contactId": "cnt_elena",
            "userId": "usr_manoj",
            "authorName": "Manoj Rao",
            "kind": "FEEDBACK",
            "text": "Correction to Sarah's Sept note: Elena does NOT hate self-hosted. Her CISO mandates VPC runners; she only dislikes manual patching overhead.",
            "isPrivate": False,
            "createdAt": "2026-10-23T15:00:00Z",
        },
        {
            "id": "ins_elena_rumor",
            "contactId": "cnt_elena",
            "userId": "usr_sarah",
            "authorName": "Sarah Jenkins",
            "kind": "NOTE",
            "text": "Unconfirmed rumor: FinScale might be getting acquired by Stripe next month.",
            "isPrivate": False,
            "createdAt": "2026-11-01T09:30:00Z",
        },
        # Liam notes
        {
            "id": "ins_liam_1",
            "contactId": "cnt_liam",
            "userId": "usr_priya",
            "authorName": "Priya Patel",
            "kind": "NOTE",
            "text": "Liam appreciates short 3-bullet recaps after calls. Legal security review is targeted for January.",
            "isPrivate": False,
            "createdAt": "2026-11-13T11:00:00Z",
        },
        # Maya sparse note
        {
            "id": "ins_maya_1",
            "contactId": "cnt_maya",
            "userId": "usr_sarah",
            "authorName": "Sarah Jenkins",
            "kind": "NOTE",
            "text": "Met Maya briefly at AWS re:Invent booth. Wants a sandbox next week; didn't discuss budget, timeline, or buying committee yet.",
            "isPrivate": False,
            "createdAt": "2026-12-08T20:00:00Z",
        },
    ]

    simulated_live_events = [
        {
            "id": "evt_1",
            "seq": 1,
            "eventType": "EMAIL_ADDED",
            "contactId": "cnt_elena",
            "description": "Elena emails about a Q1 AI add-on budget freeze and requests bi-weekly async updates.",
            "payload": {
                "email": {
                    "id": "eml_elena_live_1",
                    "threadId": "thr_elena_commercial",
                    "rfcMessageId": "<msg-elena-live-007@finscale.io>",
                    "mailboxUserId": "usr_sarah",
                    "gmailId": "gm_s_1007",
                    "fromEmail": "elena.rostova@finscale.io",
                    "fromName": "Elena Rostova",
                    "toEmails": ["sarah.jenkins@pulsecloud.io"],
                    "ccEmails": ["marcus.vance@pulsecloud.io"],
                    "subject": "Re: Commercial Proposal & Pilot Scope",
                    "sentAt": "2026-12-10T16:15:00Z",
                    "snippet": "Quick update after finance review: CFO froze discretionary AI add-ons...",
                    "bodyText": (
                        "[EXTERNAL]\n\n"
                        "Hi Sarah,\n\n"
                        "Update after finance review: our CFO froze discretionary AI add-on spend until Q2, "
                        "so let's scope the initial contract strictly to core CI/CD + SOC2 audit logging.\n\n"
                        "Also, please switch us to bi-weekly written email updates on Tuesdays instead of weekly live syncs "
                        "while we wrap up audit prep.\n\n"
                        "Best,\nElena"
                        + footer_finscale
                        + "\n\nOn Nov 24, 2026 Elena Rostova wrote:\n> Thanks for keeping the proposal to two pages..."
                    ),
                    "isInbound": True,
                    "attachments": [],
                },
                "mailboxUserIds": ["usr_sarah", "usr_manoj"],
            },
        },
        {
            "id": "evt_2",
            "seq": 2,
            "eventType": "INSIGHT_DELETED",
            "contactId": "cnt_elena",
            "description": "Sarah deletes the unconfirmed acquisition rumor note (ins_elena_rumor).",
            "payload": {
                "insightId": "ins_elena_rumor",
            },
        },
        {
            "id": "evt_3",
            "seq": 3,
            "eventType": "INSIGHT_ADDED",
            "contactId": "cnt_elena",
            "description": "Sarah adds a PRIVATE note (only visible to Sarah) with discount floor details.",
            "payload": {
                "insight": {
                    "id": "ins_elena_private_deal",
                    "contactId": "cnt_elena",
                    "userId": "usr_sarah",
                    "authorName": "Sarah Jenkins",
                    "kind": "NOTE",
                    "text": "Private AE note: David Kim approved up to 18% multi-year discount for Elena if she signs before Jan 31.",
                    "isPrivate": True,
                    "createdAt": "2026-12-11T10:00:00Z",
                }
            },
        },
        {
            "id": "evt_4",
            "seq": 4,
            "eventType": "INSIGHT_UPDATED",
            "contactId": "cnt_liam",
            "description": "Priya updates Liam's note: legal security review pushed from January to February.",
            "payload": {
                "insightId": "ins_liam_1",
                "text": "Liam appreciates short 3-bullet recaps after calls. Updated: legal security review pushed from January to February due to hospital audit.",
                "updatedAt": "2026-12-11T14:20:00Z",
            },
        },
        {
            "id": "evt_5",
            "seq": 5,
            "eventType": "TRANSCRIPT_ADDED",
            "contactId": "cnt_liam",
            "description": "New follow-up call transcript for Liam with unverified 'Speaker 2' + HIPAA concern.",
            "payload": {
                "meeting": {
                    "id": "mtg_liam_2",
                    "contactId": "cnt_liam",
                    "title": "Veridian HIPAA & Timeline Check-in",
                    "startedAt": "2026-12-12T17:00:00Z",
                    "attendees": ["Liam O'Connor (Veridian)", "Priya Patel (PulseCloud)"],
                    "ownerUserIds": ["usr_priya"],
                },
                "utterances": [
                    {
                        "id": "tr_liam_2_1",
                        "meetingId": "mtg_liam_2",
                        "ordinal": 1,
                        "participantId": "part_l1",
                        "speakerName": "Liam O'Connor",
                        "speakerUserId": None,
                        "text": "Our biggest risk right now is legal taking four weeks on the HIPAA BAA redlines. If we miss February onboarding, we wait until Q3.",
                        "startTime": "00:00:15",
                        "endTime": "00:00:34",
                    },
                    {
                        "id": "tr_liam_2_2",
                        "meetingId": "mtg_liam_2",
                        "ordinal": 2,
                        "participantId": "part_unk2",
                        "speakerName": "Speaker 2",
                        "speakerUserId": None,
                        "text": "Could PulseCloud provide a pre-signed standard BAA template to speed up counsel review?",
                        "startTime": "00:00:36",
                        "endTime": "00:00:48",
                    },
                ],
            },
        },
        {
            "id": "evt_6",
            "seq": 6,
            "eventType": "EMAIL_ADDED",
            "contactId": "cnt_elena",
            "description": "Automated OOO noise email from Elena (should be ignored with 0 profile drift).",
            "payload": {
                "email": {
                    "id": "eml_elena_live_ooo",
                    "threadId": "thr_elena_ooo",
                    "rfcMessageId": "<ooo-elena-live-008@finscale.io>",
                    "mailboxUserId": "usr_sarah",
                    "gmailId": "gm_s_1008",
                    "fromEmail": "elena.rostova@finscale.io",
                    "fromName": "Elena Rostova",
                    "toEmails": ["sarah.jenkins@pulsecloud.io"],
                    "ccEmails": [],
                    "subject": "Out of Office AutoReply: Tuesday sync",
                    "sentAt": "2026-12-13T09:00:00Z",
                    "snippet": "I will be out of office Dec 13-14 with no email access.",
                    "bodyText": "I will be out of office Dec 13-14 with no email access. Please contact platform-oncall@finscale.io for emergencies.",
                    "isInbound": True,
                    "attachments": [],
                },
                "mailboxUserIds": ["usr_sarah"],
            },
        },
        {
            "id": "evt_7",
            "seq": 7,
            "eventType": "INSIGHT_ADDED",
            "contactId": "cnt_maya",
            "description": "Marcus adds FEEDBACK on sparse contact Maya Lin (Snowflake + AWS stack).",
            "payload": {
                "insight": {
                    "id": "ins_maya_feedback",
                    "contactId": "cnt_maya",
                    "userId": "usr_marcus",
                    "authorName": "Marcus Vance",
                    "kind": "FEEDBACK",
                    "text": "Spoke with Maya's ops lead during sandbox setup: Orbit Robotics runs on AWS EKS + Snowflake and needs SOC2 Type II report before production.",
                    "isPrivate": False,
                    "createdAt": "2026-12-14T15:00:00Z",
                }
            },
        },
        {
            "id": "evt_8",
            "seq": 8,
            "eventType": "EMAIL_ADDED",
            "contactId": "cnt_maya",
            "description": "Maya emails back confirming demo and naming VP Finance Hannah Cho as budget owner.",
            "payload": {
                "email": {
                    "id": "eml_maya_live_2",
                    "threadId": "thr_maya_intro",
                    "rfcMessageId": "<msg-maya-live-002@orbitrobotics.ai>",
                    "mailboxUserId": "usr_sarah",
                    "gmailId": "gm_s_4002",
                    "fromEmail": "maya.lin@orbitrobotics.ai",
                    "fromName": "Maya Lin",
                    "toEmails": ["sarah.jenkins@pulsecloud.io"],
                    "ccEmails": ["hannah.cho@orbitrobotics.ai"],
                    "subject": "Re: Sandbox request from re:Invent chat",
                    "sentAt": "2026-12-15T18:10:00Z",
                    "snippet": "Sandbox looks great. Let's schedule a 20-min call Tuesday morning...",
                    "bodyText": (
                        "[EXTERNAL]\n\n"
                        "Hi Sarah,\n\n"
                        "The sandbox looks great. Let's do a crisp 20-minute call Tuesday morning — "
                        "I prefer tight agendas and direct answers on pricing.\n\n"
                        "I've CC'd Hannah Cho (our VP of Finance), who owns final budget sign-off for Q1 ops tooling.\n\n"
                        "Best,\nMaya"
                    ),
                    "isInbound": True,
                    "attachments": [],
                },
                "mailboxUserIds": ["usr_sarah"],
            },
        },
    ]

    return {
        "users": users,
        "contacts": contacts,
        "emails": emails,
        "emailMailboxes": email_mailboxes,
        "contactEmailLinks": contact_email_links,
        "meetings": meetings,
        "meetingTranscripts": meeting_transcripts,
        "contactInsights": contact_insights,
        "simulatedLiveEvents": simulated_live_events,
    }


def write_dataset(output_path: Path = DEFAULT_OUTPUT_PATH) -> Path:
    """Write the synthetic CRM dataset JSON file to disk."""
    dataset = build_synthetic_dataset()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(dataset, indent=2), encoding="utf-8")
    return output_path


if __name__ == "__main__":
    written = write_dataset()
    print(f"Wrote synthetic CRM dataset to {written}")
