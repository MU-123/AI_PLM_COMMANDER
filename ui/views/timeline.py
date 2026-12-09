"""Live Agent Execution view.

Drives a step-by-step, event-driven replay of the Commander pipeline. Each of
the ten workflow stages appears in sequence: pending -> running -> completed,
and a stage is only unlocked after the previous one finishes. The sidebar
workflow stepper updates dynamically as stages complete.
"""

from __future__ import annotations

import time

import streamlit as st

from ui.common import build_stages, get_run, render_header, set_page

_SYMBOLS = {"completed": "✓", "running": "⏳", "pending": "○"}


def _draw(placeholder, stages, completed: int, active: int | None) -> None:
    cards = []
    for i, s in enumerate(stages):
        if i < completed:
            state = "completed"
        elif i == active:
            state = "running"
        else:
            state = "pending"
        detail = (
            s["detail"]
            if state == "completed"
            else ("Running…" if state == "running" else "Waiting for previous step")
        )
        cards.append(
            f'<div class="ev {state}">'
            f'<span class="a">{_SYMBOLS[state]} {s["label"]}</span> '
            f'<span class="s">{state}</span><br/>'
            f'<span class="m">{detail}</span>'
            f"</div>"
        )
    placeholder.markdown(
        '<div class="panel">' + "".join(cards) + "</div>", unsafe_allow_html=True
    )


def render() -> None:
    render_header()
    run = get_run()
    if not run:
        st.info("Select an incident in Mock ServiceNow and click **Start AI Analysis**.")
        return
    if run.get("status") == "error":
        st.error(f"Analysis failed: {run['error']}")
        return

    result = run.get("result")
    number = run["number"]
    running = run.get("status") == "running"
    stages = build_stages(result.timeline) if result else build_stages([])
    total = len(stages)

    st.markdown("### Live Agent Execution")
    st.caption(
        f"**Incident {number}** • Commander Agent pipeline • every step waits for "
        "the previous one before it starts."
    )

    # While the worker is still fetching/running only the fetch stage may unlock.
    target = 1 if (running and result is None) else total
    idx = st.session_state.get("playback_index", 0)

    placeholder = st.empty()

    if idx < target:
        # reveal the next stage as "running", complete the previous ones
        st.session_state["playback_index"] = idx + 1
        _draw(placeholder, stages, idx, idx)
        time.sleep(0.5)
        st.rerun()
        return

    if running and result is None:
        # Pipeline still executing: hold on the fetch stage, poll for the result.
        _draw(placeholder, stages, 1, 1)
        st.markdown(
            '<div class="ev running"><span class="a">Commander Agent</span> '
            '<span class="s">running…</span><br/>'
            '<span class="m">Launching analysis pipeline</span></div>',
            unsafe_allow_html=True,
        )
        polls = st.session_state.get("_poll", 0) + 1
        st.session_state["_poll"] = polls
        if polls < 90:
            time.sleep(0.4)
            st.rerun()
        else:
            st.caption("Analysis is taking longer than expected…")
        return

    # All stages revealed: mark every stage completed from the real timeline.
    _draw(placeholder, stages, total, None)
    if result and result.execution_history:
        st.markdown("### Agent Decisions & Explanations")
        rows = [
            {
                "State": record.state.value,
                "Agent": record.agent,
                "Status": record.status.value,
                "Detail": record.detail,
                "Attempts": record.attempts,
                "Duration ms": record.duration_ms,
            }
            for record in result.execution_history
        ]
        st.dataframe(rows, use_container_width=True, hide_index=True)
    st.toast(f"✅ AI analysis complete for incident {number}.")
    st.success("AI analysis complete. All pipeline steps finished.")

    st.markdown("### Next Steps")
    c1, c2, c3 = st.columns(3)
    if c1.button("Open Verification", type="primary"):
        set_page("Incident Verification")
    if c2.button("Open ServiceNow Update", type="primary"):
        set_page("ServiceNow Update")
    if c3.button("Open RCA Report", type="primary"):
        set_page("RCA Report")
