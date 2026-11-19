# Traceability: Grading Criteria ↔ Requirements ↔ Evidence

The grading guide says: *for each criterion, ask yourself what evidence you will show us.*
This matrix answers that. Fill the **Evidence** column as features land (link PRs, files, screenshots,
showcase run logs). An empty evidence cell two weeks before the demo is a red flag.

| Criterion | Covered by | Evidence in demo | Evidence in repo / report | Status |
|---|---|---|---|---|
| **C1** Phases beyond coding, connected | ENV-02, ENV-10–13, ENV-20–24, ENV-40–42, ENV-50–51, ENV-60–64 | End-to-end walk on one showcase: clarifying questions → diagrams → tests running → deployment | Showcase run logs | ⬜ |
| **C2** Alignment under change | ENV-22, ENV-61–65 | One change each: requirement, design, code; show which artefacts updated | Report: how sync works + where it fails | ⬜ |
| **C3** Usability | ENV-02–05, ENV-21 | Smooth live demo | Report: developer workflow + usability work | ⬜ |
| **C4** Agent architecture + docs | NFR-01, NFR-02, NFR-06 | Architecture slide | [`architecture/overview.md`](../architecture/overview.md), README, ADRs | ⬜ |
| **C5** Developer ↔ code connection | ENV-06, ENV-24, ENV-31 | Pick one requirement, navigate to diagram and code and back | Report: did the UML help us understand the code? | ⬜ |
| **C6** End-to-end showcases, scalability | ENV-01–65 on 3 showcases, ENV-32 | Live demo on ≥ 1 showcase | `showcases/*`, comparison small/medium/large, failure log | ⬜ |
| **C7** Artefact quality | ENV-13, ENV-23, ENV-40, ENV-43, ENV-44, ENV-51 | Generated test fails on injected bug, passes after fix | Sample artefacts + quality commentary | ⬜ |

Status: ⬜ not started · 🟨 in progress · ✅ demo-ready

## Requirement → plan task

Which task of the [implementation plan §5](../implementation-plan.md) delivers which requirement. A
requirement without a task is a gap; a task without a requirement is scope creep.

| Requirement | Plan task (week) |
|---|---|
| ENV-01, ENV-10, ENV-11, ENV-12 | RequirementsAgent + P1 gate in the UI (W1) |
| ENV-13 | RequirementsAgent explain mode / critic rules (W1–W2) |
| ENV-02, ENV-04, ENV-05 | Spike A (gates, resume), activity feed, gate bar, budget-aware errors (W1–W2) |
| ENV-03 | Diagram side panel: Why? / alternative (W2) |
| ENV-06, ENV-24 | Schema v0 + IDs (W1); trace focus + code gutter (W3) |
| ENV-20, ENV-21 | DesignAgent; renderers use case + class (W1), remaining renderers + SVG (W2) |
| ENV-22 | Diff dialog, class-diagram parser → `ModelPatch` (W2) |
| ENV-23 | DesignCritic + `check_consistency` rules (W2) |
| ENV-30, ENV-31 | Python adapter scaffold + CodeAgent (W2) |
| ENV-32, ENV-65 | Python adapter (W2); LLM-fallback TS adapter (W4) |
| ENV-40, ENV-41 | `derive_test_plan`, TestAgent, `run_tests`, `req_status`, test grid (W3) |
| ENV-42 | FailureAnalyst + fix gate (W3) |
| ENV-43, ENV-44 | Demo mutants + `env demo check` (W3); one `mutmut` run (W4) |
| ENV-50, ENV-51 | Deploy templates + `verify_deploy` (W3) |
| ENV-60, ENV-61, ENV-62 | `compute_impact`, `plan_change`, `dispatch`, impact panel, bug-report path (W3) |
| ENV-63, ENV-64 | `detect_drift` + repair both ways + drift panel (W3) |
| NFR-01, NFR-02, NFR-06 | Agent registry, MCP server `env-tools`, tool loops with caps (W2–W3) |
| NFR-03, NFR-04 | `LLMClient` cache, modes, ledger (W1); fallback video (W4) |
| NFR-05 | `ArtefactStore` (W1) |
| NFR-07 | Rehearsals + `env demo check` (W4) |

## Requirement → implementation → test

**Generated** by `python scripts/trace_report.py` from `# implements: ENV-xx` comments in `src/` and
`@pytest.mark.req("ENV-xx")` markers in `tests/` ([CONTRIBUTING §5](../../CONTRIBUTING.md)). Do not
edit between the markers; CI fails if the table is stale.

<!-- trace:begin -->
| Requirement | Implemented in | Tested by | Status |
|---|---|---|---|
| ENV-01 | `src/env/orchestrator/headless.py`, `src/env/orchestrator/runner.py`, `src/env/ui/app.py` | `tests/orchestrator/test_headless.py::test_scripted_run_answers_questions_and_approves`, `tests/orchestrator/test_headless.py::test_env_run_cli_in_replay_strict_needs_no_network`, `tests/orchestrator/test_p1_flow.py::test_questions_then_requirements_then_approval`, `tests/ui/test_app.py::test_p1_end_to_end_through_the_web_ui` | ✅ |
| ENV-02 | `src/env/artefacts/store.py`, `src/env/orchestrator/graph.py`, `src/env/orchestrator/headless.py`, `src/env/orchestrator/runner.py`, `src/env/ui/app.py` | `tests/artefacts/test_store.py::test_undo_restores_previous_model`, `tests/artefacts/test_store.py::test_commit_approves_elements_and_records_ids`, `tests/artefacts/test_store.py::test_reset_discards_unapproved_changes`, `tests/orchestrator/test_headless.py::test_scripted_run_answers_questions_and_approves`, `tests/orchestrator/test_p1_flow.py::test_questions_then_requirements_then_approval`, `tests/orchestrator/test_p1_flow.py::test_restart_resumes_from_checkpoint`, `tests/orchestrator/test_p2_flow.py::test_p1_approval_leads_to_the_design_gate_with_all_views`, `tests/orchestrator/test_p4_flow.py::test_design_approval_leads_to_checked_code_at_the_p4_gate`, `tests/orchestrator/test_p5_flow.py::test_tests_from_acceptance_criteria_run_and_report_per_requirement`, `tests/orchestrator/test_p5_flow.py::test_approval_commits_tests_and_revise_regenerates`, `tests/orchestrator/test_p6_flow.py::test_deployment_is_rendered_from_the_design_and_verified`, `tests/ui/test_app.py::test_p1_end_to_end_through_the_web_ui`, `tests/ui/test_app.py::test_phase_bar_follows_the_run_on_every_panel_refresh` | ✅ |
| ENV-03 | `src/env/ui/app.py` | `tests/orchestrator/test_p1_flow.py::test_revise_sends_feedback_and_reject_changes_nothing`, `tests/orchestrator/test_p2_flow.py::test_revise_regenerates_from_the_last_approval_with_feedback` | ✅ |
| ENV-04 | `src/env/orchestrator/events.py`, `src/env/ui/app.py` | `tests/orchestrator/test_p1_flow.py::test_activity_log_says_what_each_agent_does`, `tests/ui/test_app.py::test_activity_stream_sends_events`, `tests/ui/test_app.py::test_p5_gate_shows_results_per_requirement_with_oracles`, `tests/ui/test_app.py::test_p6_gate_shows_checks_and_the_traced_files`, `tests/ui/test_app.py::test_phase_bar_follows_the_run_on_every_panel_refresh` | ✅ |
| ENV-05 | `src/env/llm/client.py`, `src/env/llm/transport.py`, `src/env/orchestrator/graph.py`, `src/env/ui/app.py` | `tests/agents/test_code_agent.py::test_code_agent_fills_bodies_and_rejects_everything_else`, `tests/agents/test_design_agent.py::test_wrong_references_are_dropped_and_reported_not_applied`, `tests/llm/test_client.py::test_invalid_json_is_repaired_at_most_twice`, `tests/llm/test_ping.py::test_ping_reports_success`, `tests/llm/test_ping.py::test_ping_without_key_explains_what_to_do`, `tests/llm/test_transport.py::test_other_errors_are_reported_without_the_key`, `tests/llm/test_transport.py::test_retries_are_bounded_and_the_last_error_is_reported`, `tests/orchestrator/test_headless.py::test_scripted_run_stops_at_error_gates`, `tests/orchestrator/test_p1_flow.py::test_llm_error_becomes_a_gate_with_retry`, `tests/orchestrator/test_p1_flow.py::test_invalid_draft_is_repaired_by_the_agent_before_the_developer_sees_it`, `tests/orchestrator/test_p1_flow.py::test_draft_that_stays_invalid_stops_at_an_error_gate_not_a_crash`, `tests/orchestrator/test_p2_flow.py::test_invalid_view_is_repaired_or_stops_at_an_error_gate`, `tests/orchestrator/test_p5_flow.py::test_runner_works_with_a_relative_project_path_and_reports_collection_errors`, `tests/render/test_renderers.py::test_broken_plantuml_raises_render_error`, `tests/test_cli.py::test_ping_without_key_fails_cleanly`, `tests/ui/test_app.py::test_invalid_draft_gate_offers_guidance_and_reject` | ✅ |
| ENV-06 | `src/env/artefacts/ids.py`, `src/env/artefacts/model.py`, `src/env/artefacts/ops.py` | `tests/artefacts/test_ids.py::test_allocator_counts_per_prefix_with_three_digits`, `tests/artefacts/test_ids.py::test_allocator_continues_from_stored_counters`, `tests/artefacts/test_ops.py::test_add_assigns_ids_in_code_and_resolves_handles`, `tests/artefacts/test_ops.py::test_handles_inside_nested_lists_get_field_specific_prefixes`, `tests/render/test_renderers.py::test_every_element_carries_its_id_as_link`, `tests/render/test_renderers.py::test_svg_has_a_clickable_link_for_every_id`, `tests/render/test_views.py::test_every_diagram_renders_with_clickable_ids`, `tests/ui/test_app.py::test_design_gate_shows_diagram_tabs_and_element_traces`, `tests/ui/test_app.py::test_code_gate_shows_checks_and_trace_ids_link_back_to_the_design` | ✅ |
| ENV-10 | `src/env/agents/requirements.py` | `tests/agents/test_requirements_agent.py::test_draft_becomes_a_patch_with_ids_acceptance_criteria_and_clarifications` | ✅ |
| ENV-11 | `src/env/agents/requirements.py`, `src/env/orchestrator/graph.py` | `tests/agents/test_requirements_agent.py::test_asks_clarifying_questions_instead_of_guessing`, `tests/agents/test_requirements_agent.py::test_previous_answers_are_given_back_to_the_model`, `tests/agents/test_requirements_agent.py::test_no_more_than_two_question_rounds`, `tests/orchestrator/test_p1_flow.py::test_questions_then_requirements_then_approval`, `tests/orchestrator/test_p1_flow.py::test_developer_can_skip_questions_and_accept_assumptions` | ✅ |
| ENV-12 | `src/env/artefacts/ops.py`, `src/env/artefacts/store.py`, `src/env/orchestrator/graph.py`, `src/env/ui/app.py` | `tests/agents/test_requirements_agent.py::test_feedback_and_current_draft_are_sent_when_revising`, `tests/artefacts/test_ops.py::test_update_rename_and_reapproval`, `tests/artefacts/test_store.py::test_commit_approves_elements_and_records_ids`, `tests/orchestrator/test_p1_flow.py::test_revise_sends_feedback_and_reject_changes_nothing`, `tests/orchestrator/test_p1_flow.py::test_invalid_draft_is_repaired_by_the_agent_before_the_developer_sees_it`, `tests/orchestrator/test_p2_flow.py::test_revise_regenerates_from_the_last_approval_with_feedback`, `tests/orchestrator/test_p4_flow.py::test_revise_regenerates_the_code_from_the_approved_design`, `tests/orchestrator/test_p5_flow.py::test_approval_commits_tests_and_revise_regenerates`, `tests/ui/test_app.py::test_p1_end_to_end_through_the_web_ui` | ✅ |
| ENV-13 | `src/env/agents/requirements.py` | `tests/agents/test_requirements_agent.py::test_draft_becomes_a_patch_with_ids_acceptance_criteria_and_clarifications` | ✅ |
| ENV-20 | `src/env/agents/design.py`, `src/env/render/plantuml/classes.py`, `src/env/render/plantuml/component.py`, `src/env/render/plantuml/deployment.py`, `src/env/render/plantuml/domain.py`, `src/env/render/plantuml/sequence.py`, `src/env/render/plantuml/state.py`, `src/env/render/plantuml/usecase.py` | `tests/agents/test_design_agent.py::test_all_views_build_a_valid_connected_model`, `tests/agents/test_design_agent.py::test_wrong_references_are_dropped_and_reported_not_applied`, `tests/agents/test_design_agent.py::test_context_shows_ids_for_the_next_view`, `tests/orchestrator/test_p2_flow.py::test_p1_approval_leads_to_the_design_gate_with_all_views`, `tests/render/test_renderers.py::test_use_case_diagram_golden`, `tests/render/test_renderers.py::test_class_diagram_golden`, `tests/render/test_views.py::test_every_view_is_listed_in_4_plus_1_order`, `tests/render/test_views.py::test_view_golden`, `tests/render/test_views.py::test_business_rule_appears_by_id_in_sequence_and_state_machine` | ✅ |
| ENV-21 | `src/env/render/svg.py` | `tests/render/test_renderers.py::test_svg_has_a_clickable_link_for_every_id`, `tests/render/test_renderers.py::test_labels_with_brackets_braces_and_ampersands_render_verbatim`, `tests/render/test_renderers.py::test_svg_cache_avoids_rerendering`, `tests/render/test_views.py::test_every_view_is_listed_in_4_plus_1_order`, `tests/render/test_views.py::test_every_diagram_renders_with_clickable_ids`, `tests/ui/test_app.py::test_design_gate_shows_diagram_tabs_and_element_traces` | ✅ |
| ENV-22 | `src/env/render/plantuml/sequence.py` | `tests/render/test_renderers.py::test_rename_shows_up_everywhere_the_operation_is_used`, `tests/render/test_views.py::test_renaming_an_operation_updates_class_and_sequence_diagram` | ✅ |
| ENV-23 | — | — | ⬜ |
| ENV-24 | `src/env/agents/design.py`, `src/env/artefacts/model.py`, `src/env/artefacts/validate.py` | `tests/agents/test_design_agent.py::test_all_views_build_a_valid_connected_model`, `tests/artefacts/test_validate.py::test_dangling_reference_is_reported`, `tests/render/test_renderers.py::test_every_element_carries_its_id_as_link`, `tests/ui/test_app.py::test_design_gate_shows_diagram_tabs_and_element_traces` | ✅ |
| ENV-30 | `src/env/adapters/python/__init__.py`, `src/env/agents/code.py` | `tests/agents/test_code_agent.py::test_skeleton_matches_the_design_with_zero_drift`, `tests/agents/test_code_agent.py::test_code_agent_fills_bodies_and_rejects_everything_else`, `tests/orchestrator/test_p4_flow.py::test_design_approval_leads_to_checked_code_at_the_p4_gate` | ✅ |
| ENV-31 | `src/env/adapters/python/__init__.py`, `src/env/agents/code.py`, `src/env/consistency/drift.py` | `tests/agents/test_code_agent.py::test_skeleton_matches_the_design_with_zero_drift`, `tests/agents/test_code_agent.py::test_code_agent_fills_bodies_and_rejects_everything_else`, `tests/agents/test_code_agent.py::test_generated_code_runs_and_enforces_the_rule`, `tests/agents/test_code_agent.py::test_interfaces_show_the_real_constructor_of_every_class`, `tests/agents/test_code_agent.py::test_attributes_set_in_init_are_not_mistaken_for_the_init_method`, `tests/orchestrator/test_p4_flow.py::test_design_approval_leads_to_checked_code_at_the_p4_gate`, `tests/ui/test_app.py::test_code_gate_shows_checks_and_trace_ids_link_back_to_the_design` | ✅ |
| ENV-32 | `src/env/adapters/base.py`, `src/env/adapters/python/__init__.py` | — | 🟨 untested |
| ENV-40 | `src/env/agents/test.py`, `src/env/testing/derive.py` | `tests/orchestrator/test_p5_flow.py::test_tests_from_acceptance_criteria_run_and_report_per_requirement`, `tests/orchestrator/test_p5_flow.py::test_test_agent_never_sees_the_implementation`, `tests/orchestrator/test_p5_flow.py::test_fixtures_used_in_a_body_become_parameters` | ✅ |
| ENV-41 | `src/env/testing/runner.py` | `tests/orchestrator/test_p5_flow.py::test_tests_from_acceptance_criteria_run_and_report_per_requirement`, `tests/orchestrator/test_p5_flow.py::test_approval_commits_tests_and_revise_regenerates`, `tests/orchestrator/test_p5_flow.py::test_runner_catches_an_injected_bug_and_hides_secrets`, `tests/orchestrator/test_p5_flow.py::test_runner_works_with_a_relative_project_path_and_reports_collection_errors`, `tests/ui/test_app.py::test_p5_gate_shows_results_per_requirement_with_oracles` | ✅ |
| ENV-42 | — | — | ⬜ |
| ENV-43 | — | `tests/orchestrator/test_p5_flow.py::test_runner_catches_an_injected_bug_and_hides_secrets` | 🟨 test only |
| ENV-44 | — | — | ⬜ |
| ENV-50 | `src/env/deploy/render.py`, `src/env/render/plantuml/deployment.py` | `tests/orchestrator/test_p6_flow.py::test_deployment_is_rendered_from_the_design_and_verified`, `tests/orchestrator/test_p6_flow.py::test_web_app_listens_on_all_interfaces_in_the_container` | ✅ |
| ENV-51 | `src/env/deploy/verify.py` | `tests/orchestrator/test_p6_flow.py::test_deployment_is_rendered_from_the_design_and_verified`, `tests/orchestrator/test_p6_flow.py::test_local_smoke_test_starts_a_real_web_app_and_probes_it`, `tests/orchestrator/test_p6_flow.py::test_without_docker_auto_mode_falls_back_to_local`, `tests/ui/test_app.py::test_p6_gate_shows_checks_and_the_traced_files` | ✅ |
| ENV-60 | — | — | ⬜ |
| ENV-61 | — | — | ⬜ |
| ENV-62 | — | — | ⬜ |
| ENV-63 | `src/env/consistency/drift.py` | `tests/agents/test_code_agent.py::test_drift_detects_hand_edits`, `tests/agents/test_code_agent.py::test_attributes_set_in_init_are_not_mistaken_for_the_init_method`, `tests/agents/test_code_agent.py::test_entry_point_glue_classes_are_not_drift` | ✅ |
| ENV-64 | — | — | ⬜ |
| ENV-65 | — | — | ⬜ |
| NFR-01 | `src/env/agents/design.py`, `src/env/agents/registry.py`, `src/env/agents/test.py` | — | 🟨 untested |
| NFR-02 | `src/env/deploy/verify.py`, `src/env/testing/runner.py` | `tests/orchestrator/test_p5_flow.py::test_runner_catches_an_injected_bug_and_hides_secrets`, `tests/orchestrator/test_p6_flow.py::test_local_smoke_test_starts_a_real_web_app_and_probes_it` | ✅ |
| NFR-03 | `src/env/llm/client.py`, `src/env/llm/config.py`, `src/env/llm/transport.py` | `tests/llm/test_client.py::test_replay_calls_api_once_then_serves_from_cache`, `tests/llm/test_client.py::test_replay_strict_never_goes_live`, `tests/llm/test_client.py::test_daily_token_limit_raises_budget_exhausted_before_calling`, `tests/llm/test_transport.py::test_payment_required_means_budget_exhausted`, `tests/llm/test_transport.py::test_budget_exhausted_is_never_retried` | ✅ |
| NFR-04 | `src/env/llm/cache.py`, `src/env/llm/client.py` | `tests/llm/test_client.py::test_ledger_counts_tokens_per_agent_and_phase`, `tests/llm/test_client.py::test_reasoning_level_is_part_of_the_cache_key`, `tests/llm/test_transport.py::test_reasoning_level_is_sent_to_openrouter` | ✅ |
| NFR-05 | `src/env/artefacts/model.py`, `src/env/artefacts/store.py` | `tests/artefacts/test_store.py::test_init_creates_git_repo_with_empty_model`, `tests/artefacts/test_store.py::test_apply_writes_model_and_patch_log` | ✅ |
| NFR-06 | `src/env/llm/client.py` | `tests/agents/test_requirements_agent.py::test_no_more_than_two_question_rounds`, `tests/llm/test_client.py::test_invalid_json_is_repaired_at_most_twice`, `tests/orchestrator/test_p1_flow.py::test_invalid_draft_is_repaired_by_the_agent_before_the_developer_sees_it`, `tests/orchestrator/test_p1_flow.py::test_draft_that_stays_invalid_stops_at_an_error_gate_not_a_crash`, `tests/orchestrator/test_p2_flow.py::test_invalid_view_is_repaired_or_stops_at_an_error_gate` | ✅ |
| NFR-07 | — | — | ⬜ |
<!-- trace:end -->
