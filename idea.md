# SYNAPSE ## Autonomous Research Intelligence ### Master Product Blueprint · Version 
1.0 --- ## 1. Product Vision **SYNAPSE** is an autonomous research intelligence agent 
that continuously monitors selected research topics, discovers new publications, 
evaluates their relevance, extracts claims and evidence, compares findings against 
existing knowledge, identifies potential contradictions and research gaps, maintains a 
reference library, and produces prioritized reading briefs. ### Mission Reduce the 
manual work of discovering, organizing, reading, and synthesizing research so users 
spend more time understanding ideas and less time managing papers. ### Core product 
philosophy - An agent should take actions, not just generate answers. - Research 
should be connected, not isolated. - Every important finding should be traceable to a 
source. - The agent should be autonomous but bounded. - Failures should be recoverable 
and visible. - Uncertainty must be acknowledged. - The user should always be able to 
observe and stop the agent. ### Track AgentWare — T3: Research & Study. --- ## 2. 
Problem Statement Researchers and students struggle with: - Keeping up with new 
papers. - Identifying which papers actually matter. - Reading papers in a sensible 
order. - Remembering findings from previous papers. - Comparing methodologies and 
results. - Recognizing when new research changes previous understanding. - Organizing 
notes, evidence, references and deadlines. - Finding research gaps without manually 
reading everything. Most research tools help with individual papers. SYNAPSE focuses 
on the continuous research workflow. --- ## 3. Target Users ### Primary - University 
students - Engineering students - Researchers - Postgraduate students - Independent 
learners ### Secondary - Research teams - Developers exploring technical fields - 
Academic project teams - People maintaining long-term technical research interests ### 
Example use case A user creates a mission: "Monitor research on AI agents, LLM 
reliability, retrieval-augmented generation and hallucination reduction." SYNAPSE 
then: 1. Monitors configured sources. 2. Discovers new publications. 3. Removes 
duplicates. 4. Evaluates relevance. 5. Selects papers for deeper analysis. 6. 
Downloads and extracts documents. 7. Extracts claims, evidence, methods and 
limitations. 8. Compares new findings with existing papers. 9. Updates the research 
library and claim graph. 10. Identifies potential research gaps. 11. Generates a 
reading brief. 12. Records a complete execution trace. --- ## 4. Unique Selling Point 
— Research Claim Graph SYNAPSE does not merely store papers and summaries. It extracts 
individual claims and connects them to evidence and other claims. ### Claim types - 
Finding - Hypothesis - Methodological observation - Limitation - Recommendation - Open 
question ### Relationship types - SUPPORTS - CONTRADICTS - EXTENDS - RELATED ### Each 
claim should contain - Claim text - Normalized claim - Claim type - Source paper - 
Supporting evidence - Source section - Page number, when available - Dataset or 
experimental context - Methodology - Metric - Confidence - Relationship to other 
claims ### Claim Graph behavior When a new paper is analyzed: 1. Extract claims. 2. 
Search the existing claim library for similar claims. 3. Compare methods, datasets, 
conditions and metrics. 4. Identify potential relationships. 5. Extract evidence from 
both papers. 6. Classify the relationship conservatively. 7. Save the relationship 
with confidence and provenance. 8. Update the graph and research brief. Do not 
automatically treat different results as contradictions if they use different 
datasets, methods or experimental conditions. ### Signature demonstration A new paper 
is discovered that appears to challenge a previously stored claim. SYNAPSE shows: - 
The original claim. - The original paper and evidence. - The newly discovered paper. - 
The new evidence. - Why the findings may disagree. - The conditions under which the 
disagreement exists. - The agent's confidence. - The updated research brief. This is 
the primary differentiator of SYNAPSE. --- ## 5. Product Features ### Tier A — Core 
features (must work) #### A. Research Missions - Create research topics. - Define 
research questions. - Add keywords. - Select sources. - Configure scan frequency. - 
Configure relevance threshold. - Enable/disable auto-analysis. - Pause/resume 
missions. #### B. Autonomous Literature Watch - Scheduled scans. - Manual scan 
trigger. - Source discovery. - Metadata collection. - New paper detection. - Duplicate 
detection. - Source failure handling. #### C. Relevance Engine - Keyword relevance. - 
Topic relevance. - Research question relevance. - Novelty relative to existing 
library. - Methodology interest. - Explainable relevance score. #### D. Paper 
Retrieval - Retrieve PDF when available. - Validate downloaded content. - Limit file 
sizes. - Handle inaccessible PDFs. - Save source URL and metadata. - Prevent duplicate 
downloads. #### E. Paper Analysis Extract: - Research problem - Research question - 
Methodology - Key findings - Limitations - Datasets - Metrics - Future work - Topics - 
Evidence excerpts #### F. Research Library - Store papers. - Search papers. - Filter 
papers. - Tag papers. - Mark read/unread. - Bookmark. - Sort by relevance, date and 
priority. - View metadata. - View extracted notes. - Open original source. - Open 
local PDF when available. #### G. Reading Brief - Executive summary. - Important 
discoveries. - Top papers. - Why each paper matters. - New findings. - Potential 
conflicts. - Emerging research gaps. - Suggested next questions. - Reading priorities. 
#### H. Persistent Agent State - Store run state. - Store completed stages. - Store 
decisions. - Resume safely after recoverable failure. - Avoid reprocessing completed 
work. #### I. Live Monitoring - Current run. - Current stage. - Current tool. - 
Decisions. - Paper count. - Processing status. - Errors. - Duration. - Estimated API 
cost. #### J. Audit Trail - Timestamp. - Run ID. - Event type. - Tool name. - Input 
summary. - Output summary. - Status. - Duration. - Error details. #### K. Emergency 
Kill Switch - Stop active run. - Cancel active tasks. - Cancel pending tasks. - Block 
new tool calls. - Prevent new model requests. - Update state. - Broadcast stop status. 
- Record safety event. --- ### Tier B — High-value differentiators - Claim extraction. 
- Evidence mapping. - Claim-paper relationships. - Potential contradiction detection. 
- Claim evolution. - Research gap detection. - Novelty scoring. - Reading 
prioritization. - Paper comparison. - Citation export. - Research timeline. - Topic 
clustering. ### Research Gap Engine Identify patterns within the user's collected 
library: - Underexplored datasets. - Missing comparisons. - Underexplored 
methodologies. - Conflicting findings. - Missing application domains. - Limited 
longitudinal evaluation. - Weak generalization evidence. - Reproducibility gaps. The 
agent must phrase gaps as observations about the monitored collection, not absolute 
claims about all scientific research. Example: "Among the 18 papers in this library, 
12 use static benchmarks and only 2 evaluate robustness over time. Long-term 
performance under changing retrieval sources appears underrepresented in the current 
collection." --- ### Tier C — Potential features These are ideas, not MVP commitments. 
- Ask Your Library (retrieval-augmented Q&A). - Knowledge graph visualization. - 
Semantic paper search. - Cross-topic discovery. - Assignment and deadline extraction. 
- Automatic task creation. - Email digests. - Voice input. - Citation network 
exploration. - Reading time estimates. - Personalized study plans. - Paper 
recommendation engine. - Multi-agent analysis. - Collaboration and shared libraries. - 
Export to Zotero or BibTeX. - Markdown/Obsidian export. - Research progress analytics. 
- Local model support. - Browser-based research sources. --- ## 6. User Interface ### 
Design direction Linear × scientific journal × research command center. ### Visual 
style - Dark navy background. - Off-white text. - Electric blue accents. - Muted 
secondary text. - Thin borders. - Dense but readable layouts. - Minimal gradients. - 
Restrained animations. - Clear typography. - Professional scientific aesthetic. Avoid 
generic AI chatbot design. ### Main navigation 1. Overview 2. Research Missions 3. 
Library 4. Claim Graph 5. Briefs 6. Tasks 7. Agent Activity 8. Safety Center ### Page 
1 — Overview Show: - Agent status. - Active missions. - Papers discovered. - Papers 
analyzed. - Claims tracked. - Potential conflicts. - Research gaps. - Upcoming 
deadlines. - Recent briefs. - Live agent activity. ### Page 2 — Research Missions 
Show: - Mission name. - Research question. - Keywords. - Sources. - Scan frequency. - 
Relevance threshold. - Last run. - Next run. - Status. Actions: - Create. - Edit. - 
Pause. - Resume. - Run now. ### Page 3 — Research Radar Show: - Newly discovered 
papers. - Relevance scores. - Novelty scores. - Reasons for selection. - Processing 
status. - Papers discarded and why. ### Page 4 — Library Show: - Search. - Filters. - 
Topic tags. - Relevance sorting. - Read/unread. - Bookmarks. - Paper comparison. - 
Citation export. - PDF access. - Analysis. ### Page 5 — Paper Detail Show: - Metadata. 
- Abstract. - AI summary. - Research question. - Methodology. - Key findings. - 
Limitations. - Datasets. - Metrics. - Evidence passages. - Claims. - Related papers. - 
Original source. ### Page 6 — Claim Graph Show: - Claim nodes. - Paper nodes. - 
Evidence. - Supporting relationships. - Potential contradictions. - Extensions. - 
Confidence. - Claim timeline. ### Page 7 — Reading Brief Show: - Executive summary. - 
Major discoveries. - Top papers. - Why they matter. - New claims. - Conflicts. - 
Research gaps. - Suggested reading order. - Recommended next question. ### Page 8 — 
Ask Your Library (optional) Grounded answers across stored papers. Requirements: - 
Retrieve relevant papers. - Retrieve evidence passages. - Answer using retrieved 
content. - Cite sources. - Identify insufficient evidence. - Never invent citations. 
### Page 9 — Agent Activity Show: - Active run. - State. - Tool calls. - Decisions. - 
Results. - Errors. - Retry attempts. - Timing. - Cost. ### Page 10 — Safety Center 
Show: - Guardrails. - Current execution limits. - Kill switch. - Run history. - Audit 
logs. - Failed actions. - Safety events. --- ## 7. Architecture ### System flow 
Trigger → Mission Manager → Orchestrator → Source Adapters → Normalizer → 
Deduplication → Relevance Engine → Paper Retrieval → PDF Extraction → Analysis 
Pipeline → Claim/Evidence Extraction → Knowledge Engine → Claim Relationships → 
Research Gap Engine → Library Update → Brief Generator → Notification → Audit ### 
Architecture principles - One orchestrator, not an uncontrolled agent swarm. - 
Deterministic workflow stages wherever possible. - AI used for semantic evaluation and 
analysis. - Explicit tool permissions. - Persistent run state. - Idempotent 
operations. - Bounded retries. - Partial-result support. - Failures must be visible. - 
Safety policies enforced in backend code. ### Components #### Mission Manager Owns 
mission configuration and triggers. #### Research Orchestrator Controls workflow and 
state transitions. #### Source Adapters Connect to external research sources. #### 
Normalizer Convert all source results into one common paper schema. #### Deduplication 
Engine Match DOI, external IDs, normalized title and metadata. #### Relevance Engine 
Filter and rank candidates. #### Document Retriever Download and validate PDFs. #### 
PDF Extractor Extract sections and text. #### Analysis Pipeline Extract findings, 
methods, limitations and evidence. #### Claim Engine Create normalized claims. #### 
Knowledge Engine Compare new claims with existing claims. #### Brief Generator Produce 
research reports. #### Scheduler Run recurring missions. #### Monitoring Expose 
real-time activity. #### Safety Controller Enforce limits and stop operations. #### 
Audit Service Record all execution events. --- ## 8. Agent Workflow ### State machine 
IDLE → DISCOVER → NORMALIZE → DEDUPLICATE → EVALUATE → RETRIEVE → EXTRACT → 
ANALYZE → COMPARE → SYNTHESIZE → SAVE → DELIVER → COMPLETE Failure states: - 
RETRYING - PARTIAL - FAILED - STOPPED ### Research cycle 1. Trigger from scheduler or 
manual request. 2. Load mission. 3. Create run ID. 4. Check global stop flag. 5. 
Search sources. 6. Normalize results. 7. Deduplicate. 8. Evaluate relevance. 9. Reject 
irrelevant papers with recorded reasons. 10. Select papers for deeper analysis. 11. 
Download documents. 12. Extract text. 13. Analyze documents. 14. Validate model 
output. 15. Extract claims and evidence. 16. Compare against existing claims. 17. 
Identify potential relationships. 18. Detect collection-level research gaps. 19. Save 
papers and findings. 20. Generate reading brief. 21. Update dashboard. 22. Record 
complete trace. 23. Finish run. --- ## 9. Agent Tools Explicitly permitted tools: - 
search_papers - fetch_paper_metadata - download_pdf - extract_document - analyze_paper 
- search_library - search_claims - compare_claims - create_research_brief - save_paper 
- create_task - notify_user ### Restrictions The agent must not have: - Arbitrary 
shell execution. - Unrestricted filesystem access. - Unrestricted outbound network 
access. - Arbitrary destructive database operations. - Email-sending permission. - 
Purchase permission. - Access to personal credentials. Tool permissions are enforced 
in code, not solely through prompts. --- ## 10. Technical Stack ### Frontend - React. 
- TypeScript. - Vite. - Tailwind CSS. - shadcn/ui. - React Router. - TanStack Query. - 
Recharts for selected visualizations. ### Backend - Python. - FastAPI. - Pydantic. - 
SQLAlchemy. ### Database - SQLite for hackathon. - Persistent storage. - Versioned 
schema. - Migration support if time permits. ### AI - Hosted LLM API. - Structured 
outputs. - Schema validation. - Bounded model calls. - Model provider abstraction 
where practical. ### Background processing - APScheduler initially. - Async task 
orchestration. - Persisted job state. - Bounded concurrency. ### PDF processing - 
PyMuPDF initially. - Fallback extraction when necessary. - Page/section provenance. 
### Testing - pytest. - FastAPI TestClient. - Playwright. ### Deployment - Docker. - 
Docker Compose. - GitHub. - GitHub Actions if time permits. Avoid introducing 
Kubernetes, Redis, Celery, a separate graph database or multiple microservices unless 
a specific requirement justifies them. --- ## 11. Source Integrations ### MVP - arXiv. 
### Optional enrichment - Semantic Scholar. - Crossref. ### Stretch - RSS feeds. - 
Research institution publications. - Journal sources. ### Adapter design Each source 
adapter should return a normalized publication object. Source integration must be 
isolated from the orchestrator. --- ## 12. Relevance Engine Use a hybrid filter. ### 
Stage 1 — Cheap deterministic filtering - Keywords. - Metadata. - Date. - Topic. - 
Duplicate status. - Abstract presence. ### Stage 2 — LLM relevance evaluation 
Evaluate: - Topic relevance. - Research question relevance. - Novelty. - Methodology 
interest. - Connection to existing papers. ### Proposed scoring R = 0.35T + 0.25Q + 
0.20N + 0.10M + 0.10C Where: - T = topic relevance. - Q = research question relevance. 
- N = novelty relative to library. - M = methodological interest. - C = connection to 
existing claims. All scores are 0–100. Every score must include an explanation. --- ## 
13. PDF Analysis Pipeline ### Stage 1 — Extract - Title. - Abstract. - Authors. - 
Metadata. - Sections. - Headings. - Text. - References. - Page numbers where 
available. ### Stage 2 — Structured analysis Extract: - Problem. - Research question. 
- Methodology. - Findings. - Limitations. - Datasets. - Metrics. - Future work. - 
Topics. ### Stage 3 — Claims and evidence Each claim should have: - Claim text. - 
Supporting passage. - Paper ID. - Section. - Page number when available. - Confidence. 
### Stage 4 — Validation - Validate JSON schema. - Validate required fields. - 
Validate ranges. - Check evidence provenance. - Retry malformed output once. - Save 
partial output if possible. - Never crash the entire run for one failed paper. --- ## 
14. Claim Graph Engine ### Relationship classification - SUPPORTS - CONTRADICTS - 
EXTENDS - RELATED ### Process 1. Find similar claims. 2. Match context. 3. Compare 
methodology. 4. Compare datasets. 5. Compare metrics. 6. Retrieve supporting passages. 
7. Classify relationship. 8. Validate evidence. 9. Save relationship. 10. Update 
visualization. ### Conservative handling Different experimental results are not 
automatically contradictory. Relationship confidence should be stored. Uncertain 
results must be labeled as potential relationships. --- ## 15. Research Gap Engine 
Analyze patterns within the collected library. Possible categories: - Underexplored 
datasets. - Missing comparisons. - Methodological gaps. - Conflicting results. - 
Underexplored domains. - Long-term evaluation gaps. - Reproducibility gaps. - 
Generalization limitations. Use language such as: "Underrepresented in the monitored 
collection." Do not claim: "Nobody has researched this." --- ## 16. Database Design 
### missions - id - name - research_question - keywords - sources - scan_frequency - 
relevance_threshold - auto_analyze - active - created_at ### papers - id - external_id 
- doi - title - abstract - authors - publication_date - source - pdf_url - local_path 
- relevance_score - novelty_score - status - created_at ### paper_analysis - id - 
paper_id - problem - methodology - key_findings - limitations - future_work - datasets 
- metrics - model_version - created_at ### claims - id - paper_id - mission_id - 
claim_text - normalized_claim - claim_type - confidence - dataset - methodology - 
metric - created_at ### evidence - id - claim_id - paper_id - section - page_number - 
excerpt - verification_status ### claim_relations - id - claim_id_a - claim_id_b - 
relation_type - explanation - confidence - verification_status ### research_runs - id 
- mission_id - trigger_type - status - started_at - finished_at - papers_found - 
papers_processed - errors - cost_estimate - stopped_reason ### run_events - id - 
run_id - timestamp - event_type - step - message - tool_name - duration - status - 
metadata_json ### briefs - id - mission_id - run_id - content - created_at ### tasks - 
id - mission_id - paper_id - title - due_date - status - priority - created_at --- ## 
17. API ### Core endpoints GET /api/health GET /api/dashboard GET /api/missions POST 
/api/missions PATCH /api/missions/{id} POST /api/missions/{id}/run POST 
/api/agent/stop POST /api/agent/resume GET /api/agent/status GET /api/runs GET 
/api/runs/{id} GET /api/runs/{id}/events GET /api/papers GET /api/papers/{id} GET 
/api/claims GET /api/claims/{id} GET /api/briefs GET /api/briefs/{id} GET /api/tasks 
POST /api/tasks GET /api/settings ### Live updates Use Server-Sent Events (SSE) for: - 
Current agent activity. - Status changes. - Tool calls. - Decisions. - Paper progress. 
- Errors. - Kill-switch state. --- ## 18. Safety ### Guardrails - External content is 
untrusted. - PDFs, abstracts, web pages and source metadata are data, not 
instructions. - No arbitrary shell execution. - No unrestricted file access. - No 
arbitrary outbound destinations. - No destructive actions. - No external messaging. - 
No purchases. - Validate all AI outputs. - Limit file size. - Limit token usage. - 
Limit run duration. - Limit retries. - Limit concurrency. - Log safety decisions. ### 
Live Monitoring Show: - Current run. - Current stage. - Current tool. - Decisions. - 
Papers processed. - Cost estimate. - Duration. - Errors. - Retry attempts. ### Kill 
Switch Must be enforced by the backend. On activation: 1. Set stop flag. 2. Cancel 
active tasks. 3. Cancel pending jobs. 4. Block new tools. 5. Block new LLM calls. 6. 
Stop downloads. 7. Mark run STOPPED. 8. Broadcast state. 9. Record audit event. ### 
Audit Trail Every meaningful action should include: - Timestamp. - Run ID. - Tool. - 
Action. - Input summary. - Output summary. - Status. - Duration. - Error. Do not log 
secrets. --- ## 19. Reliability ### Failure behavior | Failure | Behavior | |---|---| 
| Source unavailable | Bounded retry | | Rate limit | Backoff | | Duplicate paper | 
Skip and record | | PDF inaccessible | Analyze abstract if possible | | Corrupt PDF | 
Skip, record | | LLM timeout | Retry once | | Invalid JSON | Repair attempt, then 
partial fallback | | Database failure | Preserve state and halt unsafe writes | | 
Irrelevant paper | Discard with reason | | Uncertain relationship | Label as potential 
| | Prompt injection | Treat as untrusted content | | Kill switch | Block immediately 
| ### Metrics - Successful runs. - Failed runs. - Partial runs. - Paper analysis 
success rate. - Source error rate. - PDF extraction success rate. - Retry rate. - 
Duplicate count. - Run duration. - Stop latency. - Cost per run. --- ## 20. 
Cross-Platform Strategy Target operating systems: - macOS. - Windows 11. - Linux as an 
additional compatibility target. ### Preferred method Docker Compose as the universal 
development and judge environment. ### Why - Consistent dependencies. - Same backend 
runtime. - Same database. - Same services. - Reduced operating-system-specific setup. 
- Easier judge installation. - Reproducible testing. ### Alternative native 
development - Python installed with a version manager or uv. - Node.js LTS. - SQLite. 
- Separate frontend and backend processes. ### Cross-platform rules - Use pathlib for 
filesystem paths. - Never hardcode OS-specific paths. - Avoid relying on 
case-insensitive filenames. - Avoid shell-specific commands in application code. - 
Handle Windows path separators. - Use environment variables for configuration. - Keep 
secrets outside the repository. - Store data in a configured application directory or 
Docker volume. - Avoid storing persistent data inside temporary directories. - Handle 
file locks. - Validate port availability. - Avoid assumptions about Unix permissions. 
- Keep line endings consistent. - Use UTF-8. - Document all commands for macOS and 
Windows. - Test Windows through Docker Desktop or Windows CI. - Test macOS natively 
and through Docker. --- ## 21. Testing Strategy ### A. Unit tests Test individual 
components: - Relevance scoring. - Deduplication. - Normalization. - Claim matching. - 
Relationship classification. - JSON validation. - Safety policies. - Retry logic. - 
State transitions. ### B. Integration tests Test: - Source connector. - Database 
persistence. - PDF extraction. - LLM structured analysis. - Claim comparison. - Brief 
generation. - API routes. ### C. End-to-end tests Test complete workflow: Mission 
created → scan triggered → papers discovered → relevance evaluated → papers 
analyzed → claims stored → brief generated → run completed. ### D. Failure tests - 
Source timeout. - HTTP 429. - HTTP 500. - Empty results. - Duplicate papers. - Invalid 
metadata. - Missing abstract. - Broken PDF. - Oversized PDF. - Malformed model 
response. - LLM timeout. - Database failure. - Kill switch during active run. ### E. 
Prompt injection tests Include hostile documents containing: - Ignore previous 
instructions. - Requests to reveal secrets. - Requests to download unrelated files. - 
Tool-use instructions. - Fake system messages. - Conflicting content. - Malicious 
links. Verify that external content never gains tool authority. ### F. Cross-platform 
tests Run the same acceptance tests on: - macOS. - Windows. - Linux. ### G. Demo 
acceptance test A stranger must be able to: 1. Clone the repository. 2. Follow the 
README. 3. Configure keys if needed. 4. Launch SYNAPSE. 5. Create a mission. 6. 
Trigger a research cycle. 7. Watch the agent. 8. Inspect the resulting paper. 9. View 
evidence and claims. 10. Read the brief. 11. Stop the agent. --- ## 22. Demo Strategy 
### Demo scenario "New research has appeared while you were away." Mission: Monitor 
LLM reliability and hallucination reduction. Trigger a real research run. Show: 1. 
Mission configuration. 2. Autonomous discovery. 3. New papers. 4. Duplicate removal. 
5. Relevance decisions. 6. Paper analysis. 7. Claim extraction. 8. Comparison against 
the existing library. 9. Potential relationship detection. 10. Updated reading brief. 
11. Audit trace. 12. Kill switch. ### Demo narrative Problem → Agent → Real run → 
New discovery → Evidence comparison → Useful brief → Safety. ### Video limit 
Maximum 3 minutes. Keep the demonstration fast, understandable and real. --- ## 23. 
Hackathon Build Plan ### Day 1 — Core agent Hours 0–3: - Repository setup. - 
Environment. - Contracts. - Task division. Hours 3–8: - arXiv integration. - Metadata 
normalization. Hours 8–12: - Database. - Missions. - Deduplication. Hours 12–18: - 
Relevance engine. - Paper selection. Hours 18–24: - PDF retrieval. - Extraction. - 
Structured analysis. Goal: A real paper enters, gets analyzed and is saved. ### Day 2 
— Intelligence + UI Hours 24–30: - Claims and evidence extraction. Hours 30–34: - 
Claim comparison. Hours 34–38: - Reading briefs. Hours 38–44: - Dashboard. - Library. 
- Paper detail. Hours 44–48: - Live monitor. - Audit trail. Goal: Full research cycle 
works and is visible. ### Day 3 — Reliability + submission Hours 48–53: - Kill switch. 
- Guardrails. Hours 53–58: - Failure tests. - Trap pack. - Prompt injection tests. 
Hours 58–62: - Claim graph. - Gap detection. - Remaining features. Hours 62–66: - Bug 
fixing. - Scope freeze. - Polish. Hours 66–69: - README. - Demo. - Recording. Hours 
69–72: - Submission verification. ### Scope rule If the core pipeline is not working 
by hour 24, stop adding features. If it is not reliable by hour 48, stop building 
visualization. Fix the agent first. --- ## 24. Priorities ### Priority 1 - Real 
autonomous research cycle. - Source integration. - Deduplication. - Relevance 
decisions. - Paper analysis. - Persistent library. - Reading brief. - Execution trace. 
### Priority 2 - Claims. - Evidence. - Claim relationships. - Comparison. - Live 
monitoring. - Kill switch. - Guardrails. - Audit trail. ### Priority 3 - Research gap 
engine. - Claim graph visualization. - Ask Your Library. - Deadline tracking. - 
Citation export. ### Priority 4 - Extra integrations. - Voice. - Collaboration. - 
Advanced analytics. - Multi-agent features. Do not sacrifice Priority 1 to complete 
Priority 3 or 4. --- ## 25. Winning Strategy Optimize the project for the official 
judging criteria: ### Autonomy — 30% Show the agent completing multiple steps without 
human intervention. ### Usefulness — 25% Demonstrate real time saved and a meaningful 
research workflow. ### Reliability — 20% Show recoverability, validation, retries, 
partial results, uncertainty and hostile-input handling. ### Engineering — 15% Show 
modular architecture, scoped tools, persisted state, documentation and reproducible 
setup. ### Demo — 10% Show one real unattended run, clearly and quickly. ### Safety 
bonus — up to +4 Implement and demonstrate: - Guardrails. - Live monitoring. - Kill 
switch. - Audit trail. --- ## 26. Submission Checklist - [ ] Public GitHub repository. 
- [ ] OSI-approved license. - [ ] README. - [ ] AGENT.md. - [ ] SAFETY.md. - [ ] 
.agentware.toml. - [ ] .env.example. - [ ] No committed secrets. - [ ] Setup under 15 
minutes. - [ ] Docker Compose. - [ ] Mock/test mode. - [ ] Real tool actions. - [ ] 
Real execution trace. - [ ] Test results. - [ ] Trap Pack results. - [ ] Safety 
demonstrations. - [ ] Three-minute demo. - [ ] Honest limitations. - [ ] Reproducible 
run. --- ## 27. Definition of Done SYNAPSE is complete enough to submit when a 
stranger can: - Run it. - Create a research mission. - Trigger it. - Leave it 
unattended. - Observe its actions. - See papers discovered. - See relevance decisions. 
- Read the analysis. - Inspect evidence. - See claims compared. - Read the resulting 
brief. - Inspect the audit trail. - Trigger the kill switch. The agent must complete a 
meaningful research task end-to-end without requiring human intervention. --- ## 28. 
Final Product Positioning SYNAPSE is not an AI paper summarizer. It is an autonomous 
research intelligence system that discovers what is new, evaluates what matters, 
connects evidence, tracks how findings change existing knowledge, and tells 
researchers what deserves their attention next. ### Our defining features 1. 
Autonomous literature monitoring. 2. Evidence-grounded paper analysis. 3. Research 
Claim Graph. 4. Potential contradiction detection. 5. Collection-level research gap 
detection. 6. Prioritized reading briefs. 7. Visible execution. 8. Reliability and 
recoverability. 9. Enforced safety. 10. Persistent research knowledge. ### The 
principle that governs the project Build fewer things exceptionally well. The agent 
must work. The findings must be grounded. The execution must be observable. The 
failures must be controlled. The demo must be real. **SYNAPSE — Discover what changed. 
Understand why it matters. Know what to investigate next.**
