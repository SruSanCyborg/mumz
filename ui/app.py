import streamlit as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.router import triage
from src.gift_finder import find_gift
from src.catalog import CATALOG

st.set_page_config(page_title="Mumzworld AI", page_icon="👶", layout="centered")
st.title("Mumzworld AI")

tab_triage, tab_gift = st.tabs(["🏥 Worry Triage", "🎁 Gift Finder"])

# ── Triage tab ────────────────────────────────────────────────────────────────
with tab_triage:
    st.caption("Tell us what's worrying you — we'll point you to the right place.")

    col1, col2 = st.columns(2)
    with col1:
        age = st.number_input("Child age (months)", min_value=0, max_value=60, value=6, key="t_age")
    with col2:
        lang_t = st.selectbox("Language", ["en", "ar"], format_func=lambda x: "English" if x == "en" else "العربية", key="t_lang")

    query_t = st.text_area("What's worrying you?", height=100,
                           placeholder="e.g. My baby won't sleep / طفلتي ما تنام", key="t_query")

    if st.button("Get help", type="primary", key="t_submit") and query_t.strip():
        with st.spinner("Thinking…"):
            try:
                result = triage(query_t.strip(), int(age), lang_t)
            except Exception as e:
                st.error(f"Something went wrong: {e}")
                st.stop()

        icons = {"medical": "🏥", "product": "🛍️", "content": "📖", "unclear": "❓"}
        icon = icons.get(result.route, "❓")
        st.markdown(f"### {icon} Route: `{result.route}` — confidence {result.confidence:.0%}")

        if lang_t == "ar":
            st.markdown(
                f"<div dir='rtl' style='font-size:17px;line-height:1.8'>{result.response_to_parent}</div>",
                unsafe_allow_html=True,
            )
        else:
            st.info(result.response_to_parent)

        if result.route == "product" and result.product_skus:
            st.markdown("**Recommended products:**")
            sku_map = {p["sku"]: p for p in CATALOG}
            for sku in result.product_skus:
                if sku in sku_map:
                    p = sku_map[sku]
                    name = p.get("name_ar", p["name"]) if lang_t == "ar" else p["name"]
                    st.markdown(f"- **{sku}** {name} — AED {p['price_aed']}")

        if result.route == "medical":
            urgency_color = {"urgent": "🔴", "soon": "🟡", "routine": "🟢"}.get(result.medical_urgency, "")
            st.markdown(f"**Urgency:** {urgency_color} `{result.medical_urgency}`")
            if result.medical_red_flags:
                st.markdown("**Watch for:** " + ", ".join(result.medical_red_flags))

        with st.expander("Reasoning + raw JSON"):
            st.markdown(f"_{result.reasoning}_")
            st.json(result.model_dump())

# ── Gift Finder tab ───────────────────────────────────────────────────────────
with tab_gift:
    st.caption("Describe who you're gifting — we'll find the right products and write the message.")

    lang_g = st.selectbox("Language", ["en", "ar"],
                          format_func=lambda x: "English" if x == "en" else "العربية", key="g_lang")

    query_g = st.text_area(
        "What are you looking for?",
        height=100,
        placeholder='e.g. "thoughtful gift for a friend with a 6-month-old, under 200 AED, she likes natural products"',
        key="g_query",
    )

    if st.button("Find gifts", type="primary", key="g_submit") and query_g.strip():
        with st.spinner("Curating shortlist…"):
            try:
                result = find_gift(query_g.strip(), lang_g)
            except Exception as e:
                st.error(f"Something went wrong: {e}")
                st.stop()

        # Summary line
        budget_str = f"under {result.budget_aed:.0f} AED" if result.budget_aed else "no budget limit"
        st.markdown(
            f"**{len(result.shortlist)} gifts** for a {result.baby_age_months}-month-old · "
            f"{budget_str} · occasion: _{result.occasion}_"
        )
        if result.preferences:
            st.markdown("**Preferences detected:** " + ", ".join(result.preferences))

        st.divider()

        # Shortlist cards
        sku_map = {p["sku"]: p for p in CATALOG}
        for item in result.shortlist:
            with st.container():
                col_name, col_price = st.columns([4, 1])
                with col_name:
                    st.markdown(f"#### {item.name}")
                    st.caption(f"`{item.sku}`  ·  _{item.match_reason}_")
                with col_price:
                    st.metric("Price", f"AED {item.price_aed:.0f}")

                if lang_g == "ar":
                    st.markdown(
                        f"<div dir='rtl' style='font-size:15px;line-height:1.7'>"
                        f"💬 {item.moms_verdict_ar}</div>",
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(f"💬 _{item.moms_verdict_en}_")
                st.divider()

        # Gift messages
        st.markdown("### 📩 Ready-to-send gift message")
        col_en, col_ar = st.columns(2)
        with col_en:
            st.markdown("**English**")
            st.text_area("", value=result.gift_message_en, height=120, key="msg_en", label_visibility="collapsed")
        with col_ar:
            st.markdown("**العربية**")
            st.markdown(
                f"<div dir='rtl' style='font-size:14px;line-height:1.8;padding:8px;background:#f0f2f6;border-radius:4px'>"
                f"{result.gift_message_ar}</div>",
                unsafe_allow_html=True,
            )

        with st.expander("Reasoning + raw JSON"):
            st.markdown(f"_{result.reasoning}_")
            st.json(result.model_dump())
