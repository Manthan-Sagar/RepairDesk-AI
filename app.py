import os
from datetime import date, timedelta

import streamlit as st
from agent import PROMPT, call
from storage import Store, SLOTS

st.set_page_config(page_title="Shramii | Dispatch", page_icon="🔧", layout="wide")
st.markdown("""<style>
.block-container{max-width:1150px;padding-top:3.5rem}
[data-testid="stMetric"]{background:#edf6f3;padding:12px 18px;border-radius:12px;color:#143b35}
[data-testid="stMetric"] *{color:#143b35}
h1{letter-spacing:-1.4px} [data-testid="stSidebar"]{background:#113e39}
[data-testid="stSidebar"] *{color:#f5f9f7}
</style>""", unsafe_allow_html=True)


@st.cache_resource
def connect(day):
    return Store(day=day)


try:
    store = connect(date.today() + timedelta(days=1))
except Exception as exc:
    st.error(f"Database setup failed ({type(exc).__name__}). Check DATABASE_URL and MONGODB_URI.")
    st.stop()

rows = store.rows()
history = store.history()
with st.sidebar:
    st.title("Shramii")
    st.caption("REPAIR OPERATIONS")
    page = st.radio("Workspace", ["Overview", "Call simulator", "Schedule", "Agent activity"])
    st.divider()
    st.write("Tomorrow · " + store.day.strftime("%d %b %Y"))
    st.caption("Mock customers · Text calls")
    offline = st.toggle("Offline extraction", value=True)
    if not offline and not os.getenv("OPENCODE_API_KEY"):
        st.warning("Add OPENCODE_API_KEY to .env or use offline extraction.")
        st.stop()
    if not offline:
        st.write("DeepSeek Flash")
    st.write(store.engine.dialect.name + (" + Atlas" if store.atlas else " + mock MongoDB"))
    if store.warning:
        st.warning(store.warning)
        if st.button("Retry sync"):
            store.sync()
            st.rerun()

st.caption(f"DISPATCH   /   {store.day.strftime('%A, %d %B').upper()}")
st.title(page)
demo = [
    ("1", "Fridge leaking, City Mall, 09:00-11:00"),
    ("2", ""), ("7", ""), ("", ""), ("1", "Actually, I will not be home"),
    ("3", "Come sometime after lunch, maybe"), ("1", "Burning smell"),
    ("1", "How much will the repair cost?"), ("1", "Do not call me again"),
    ("3", "Fan noisy, Lake Road, 09:00-11:00")
]


def show(doc):
    st.subheader(doc["status"].replace("_", " ").title())
    for entry in doc["transcript"]:
        role, message = next(iter(entry.items()))
        with st.chat_message("user" if role == "customer" else "assistant"):
            st.write(message)
    if doc["detail"]:
        st.json(doc["detail"])


if page == "Overview":
    st.write("Track tomorrow’s visits and resolve calls that need attention.")
    for col, status in zip(st.columns(4), ["confirmed", "cancelled", "pending", "human"]):
        col.metric("Human review" if status == "human" else status.title(),
                   sum(r["status"] == status for r in rows))
    st.subheader("Visit queue")
    pending = [(r, pair) for r, pair in zip(rows, demo) if r["status"] == "pending" and not r["opted_out"]]
    if st.button(f"Simulate pending calls ({len(pending)})", type="primary", disabled=not pending):
        bar = st.progress(0)
        for i, (r, pair) in enumerate(pending):
            call(store, r["id"], *pair, offline=offline)
            bar.progress((i+1)/len(pending))
        st.rerun()
    st.dataframe([{k.title(): r[k] for k in ("name", "status", "slot", "technician")}
                  for r in rows], hide_index=True, use_container_width=True, height=535)
elif page == "Call simulator":
    left, right = st.columns([1, 1.1], gap="large")
    with left:
        people = {r["name"]: r for r in rows if r["slot"] and not r["opted_out"]}
        if not people:
            st.info("No callable visits remain.")
            st.stop()
        person = people[st.selectbox("Customer", list(people))]
        st.write(f'{person["technician"]}  ·  {person["slot"]}')
        st.info(PROMPT)
        with st.form(person["id"], clear_on_submit=True):
            key = st.text_input("Keypad · leave blank for no answer", max_chars=1)
            reply = st.text_area("Customer reply", placeholder="Fridge leaking, City Mall, 2 to 4")
            st.caption("Problem, landmark, slot  ·  " + " / ".join(SLOTS))
            if st.form_submit_button("Submit response", type="primary"):
                doc = call(store, person["id"], key, reply, offline=offline)
                st.session_state.last = (person["name"], doc)
                st.rerun()
    with right:
        if "last" in st.session_state:
            name, doc = st.session_state.last
            st.caption("LATEST RESPONSE  /  " + name.upper())
            show(doc)
        else:
            st.caption("The transcript and extracted details will appear here.")
elif page == "Schedule":
    st.write("Held visits stay on the calendar until the customer releases the slot.")
    for tech in sorted({r["technician"] for r in rows if r["technician"]}):
        st.subheader(tech)
        for col, slot in zip(st.columns(4), SLOTS):
            match = next((r for r in rows if r["technician"] == tech and r["slot"] == slot), None)
            with col.container(border=True):
                st.caption(slot)
                st.write(match["name"] if match else "Open")
                st.caption(match["status"].upper() if match else "AVAILABLE")
    st.write("Waiting list · " + ", ".join(r["name"] for r in rows if r["status"] == "waiting"))
else:
    only = st.checkbox("Human handoffs only")
    names = {r["id"]: r["name"] for r in rows}
    if not history:
        st.info("Run a simulated call to see its transcript.")
    for doc in history:
        if only and not doc["human"]:
            continue
        with st.expander(f'{names[doc["visit"]]}  ·  {doc["status"].upper()}  ·  {doc["reason"]}'):
            show(doc)
            st.caption(doc["_id"])
