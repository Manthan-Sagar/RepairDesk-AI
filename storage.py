"""Schedule writes and the document outbox commit together."""
import os
from datetime import date, timedelta
from uuid import uuid4

from dotenv import load_dotenv
from sqlalchemy import (JSON, Boolean, Column, Date, ForeignKey, Integer, String,
                        UniqueConstraint, create_engine, select)
from sqlalchemy.orm import DeclarativeBase, Session

load_dotenv()
SLOTS = ["09:00-11:00", "11:00-13:00", "14:00-16:00", "16:00-18:00"]
NAMES = "Asha Kabir Nisha Ravi Meera Arjun Sana Dev Priya Omar Leela Jay Tara Ali".split()
TECHS = ["Isha Rao", "Aman Das", "Neha Shah"]


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"
    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    opted_out = Column(Boolean, default=False)


class Technician(Base):
    __tablename__ = "technicians"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)


class Visit(Base):
    __tablename__ = "visits"
    id = Column(String, ForeignKey("customers.id"), primary_key=True)
    day = Column(Date, nullable=False)
    status = Column(String, default="pending")


class Waiting(Base):
    __tablename__ = "waiting_list"
    id = Column(String, ForeignKey("visits.id"), primary_key=True)
    position = Column(Integer, nullable=False)


class Booking(Base):
    __tablename__ = "schedule"
    visit = Column(String, ForeignKey("visits.id"), primary_key=True)
    day = Column(Date, nullable=False)
    tech = Column(Integer, ForeignKey("technicians.id"), nullable=False)
    slot = Column(String, nullable=False)
    __table_args__ = (UniqueConstraint("day", "tech", "slot"),)


class Response(Base):
    __tablename__ = "call_responses"
    id = Column(Integer, primary_key=True)
    visit = Column(String, ForeignKey("visits.id"))
    key = Column(String)
    document = Column(JSON, nullable=False)
    synced = Column(Boolean, default=False)


class Store:
    def __init__(self, url=None, uri=None, day=None):
        self.day = day or date.today() + timedelta(days=1)
        self.engine = create_engine(url or os.getenv("DATABASE_URL") or "sqlite:///demo.db",
                                    pool_pre_ping=True)
        Base.metadata.create_all(self.engine)
        uri = os.getenv("MONGODB_URI") if uri is None else uri
        if uri:
            from pymongo import MongoClient
        else:
            from mongomock import MongoClient
        self.atlas = bool(uri)
        self.logs = MongoClient(uri or None, serverSelectionTimeoutMS=4000)[
            os.getenv("MONGODB_DATABASE", "shramii")].calls
        self.seed()
        self.sync()

    def seed(self):
        with Session(self.engine) as db, db.begin():
            if db.scalar(select(Visit).where(Visit.day == self.day)):
                return
            for i, name in enumerate(TECHS):
                db.merge(Technician(id=i, name=name))
            for i, name in enumerate(NAMES):
                uid = f"{self.day}-{i+1:02}"
                prior = db.scalar(select(Customer).where(Customer.name == name, Customer.opted_out))
                db.add(Customer(id=uid, name=name, opted_out=bool(prior)))
                db.flush()
                db.add(Visit(id=uid, day=self.day, status="pending" if i < 10 else "waiting"))
                db.flush()
                if i < 10:
                    db.add(Booking(visit=uid, day=self.day, tech=i % 3, slot=SLOTS[i // 3]))
                else:
                    db.add(Waiting(id=uid, position=i-9))

    def rows(self):
        with Session(self.engine) as db:
            data = db.execute(select(Visit.id, Customer.name, Visit.status, Booking.slot,
                                     Technician.name.label("technician"), Customer.opted_out)
                              .join(Customer, Visit.id == Customer.id)
                              .outerjoin(Booking, Booking.visit == Visit.id)
                              .outerjoin(Technician, Technician.id == Booking.tech)
                              .where(Visit.day == self.day).order_by(Visit.id))
            return [dict(row) for row in data.mappings()]

    def history(self, uid=None):
        query = select(Response.document).join(Visit, Visit.id == Response.visit).where(
            Visit.day == self.day)
        if uid:
            query = query.where(Response.visit == uid)
        with Session(self.engine) as db:
            return list(db.scalars(query.order_by(Response.id.desc())))

    def sync(self):
        self.warning = ""
        with Session(self.engine) as db, db.begin():
            query = select(Response)
            if self.atlas:
                query = query.where(Response.synced.is_(False))
            for row in db.scalars(query):
                doc = row.document
                try:
                    self.logs.replace_one({"_id": doc["_id"]}, doc, upsert=True)
                except Exception as exc:
                    self.warning = f"MongoDB {type(exc).__name__}. Logs queued for retry."
                    return
                row.synced = self.atlas

    def decide(self, state):
        uid, detail = state["uid"], state["detail"]
        status, reason = state["status"], state["reason"]
        replacement = None
        with Session(self.engine) as db, db.begin():
            # Lock technicians in stable order for the short allocation transaction.
            db.scalars(select(Technician).order_by(Technician.id).with_for_update()).all()
            visit, person = db.get(Visit, uid), db.get(Customer, uid)
            old = db.get(Booking, uid)
            if person.opted_out or not old:
                raise ValueError("Visit is no longer callable.")
            if status == "opt_out":
                person.opted_out = True
            target = detail.get("preferred_slot")
            freed = (old.tech, old.slot)
            if status == "cancelled":
                db.delete(old)
            elif status == "allocate":
                occupied = {(b.tech, b.slot) for b in db.scalars(
                    select(Booking).where(Booking.day == self.day, Booking.visit != uid))}
                available = [(t, s) for s in SLOTS for t in range(3) if (t, s) not in occupied]
                tech = old.tech if target == old.slot else next(
                    (t for t, s in available if s == target), None)
                if tech is None and state["previous"].get("status") == "clarify":
                    status, reason = "human", "Requested slot still unavailable. Dispatcher review required."
                    detail["requires_human"] = True
                elif tech is None:
                    choices = list(dict.fromkeys(s for t, s in available))
                    status, reason = "clarify", "Slot full. Available: " + ", ".join(choices)
                else:
                    old.tech, old.slot = tech, target
                    status, reason = "confirmed", f"Booked {TECHS[tech]} at {target} as requested."
            if status == "cancelled" or (old.tech, old.slot) != freed:
                db.flush()
                next_up = db.scalar(select(Waiting).join(Visit, Visit.id == Waiting.id)
                    .join(Customer, Customer.id == Visit.id)
                    .where(Visit.day == self.day, ~Customer.opted_out)
                    .order_by(Waiting.position).limit(1))
                if next_up:
                    replacement = db.get(Customer, next_up.id).name
                    db.add(Booking(visit=next_up.id, day=self.day, tech=freed[0], slot=freed[1]))
                    db.get(Visit, next_up.id).status = "confirmed"
                    db.delete(next_up)
                    reason += f" {replacement} takes the vacancy as first on the waiting list."
            visit.status = status
            doc = dict(_id=str(uuid4()), visit=uid, key=state["key"], status=status,
                       transcript=state["transcript"] + [{"agent": reason}],
                       detail=detail, reason=reason, replacement=replacement,
                       human=status == "human", source=state.get("source"))
            db.add(Response(visit=uid, key=state["key"], document=doc))
        self.sync()
        return doc
