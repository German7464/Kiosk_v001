import secrets
import unittest

from kiosk.features.devices import feeds, group_transition
from kiosk.features.devices.recipients import SelectionError
from tests import test_recipients


class Transition(unittest.TestCase):
    setUp = test_recipients.RecipientTests.setUp
    sign_in = test_recipients.RecipientTests.sign_in
    tv, kiosk, separate = test_recipients.RecipientTests.tv, test_recipients.RecipientTests.kiosk, test_recipients.RecipientTests.separate

    def prepare(self):
        with self.db as db:
            db.execute("INSERT INTO events(title,short_description,status,created_at,updated_at) VALUES ('A','15:00','active','then','then')")
            db.execute("INSERT INTO post_access VALUES (1,2,0,1)")
            db.executemany("INSERT INTO post_recipients VALUES (1,1,?)", [(self.tv,), (self.kiosk,)])
            db.executemany("INSERT INTO device_groups VALUES (?,?)", [(1, "Office"), (2, "Hall"), (3, "A"), (4, "B")])
            db.executemany("INSERT INTO device_group_members VALUES (?,?)", [(1,self.tv),(2,self.tv),(2,self.kiosk)])
        with db:
            db.execute("BEGIN")
            return group_transition.review(db, {self.tv:1,self.kiosk:2,self.separate:3}, {1:[1]}, {3,4}, {1:1,2:3}, set())

    def apply(self, plan, compatible=True, **kwargs):
        with self.db as db:
            db.execute("BEGIN IMMEDIATE")
            group_transition.activate(db, plan, 1, plan["stamp"], compatible, **kwargs)

    def test_interruption_incompatible_stale_and_retry(self):
        plan = self.prepare()
        self.assertEqual(set(plan["posts"][0]["screens"]), {self.tv, self.kiosk})
        self.assertEqual(plan["posts"][0]["editors"], [1])
        self.assertRaises(SelectionError, self.apply, plan, False)
        self.assertRaises(InterruptedError, self.apply, plan, checkpoint=lambda: self.interrupt())
        db = self.db
        self.assertFalse(feeds.enabled(db))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM post_recipients").fetchone()[0], 2)
        with db:
            db.execute("UPDATE events SET short_description='17:00'")
        self.assertRaises(SelectionError, self.apply, plan)
        with db:
            db.execute("UPDATE events SET short_description='15:00'")
        self.apply(plan)
        self.assertRaises(SelectionError, self.apply, plan)
        self.assertEqual(feeds.role(db, 1), "system")
        self.assertEqual(feeds.role(db, 2), "staff")
        self.assertEqual(feeds.feed(db, self.tv), feeds.feed(db, self.kiosk))
        self.assertFalse(feeds.feed(db, self.separate))
        self.assertFalse(feeds.can_exit(db, 2, self.tv))
        self.assertTrue(feeds.can_exit(db, 2, self.separate))
        self.assertTrue(feeds.can_exit(db, 1, self.separate))
        self.assertEqual(feeds.permissions(db, 2, 1), (True, False, False))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM post_recipients").fetchone()[0], 0)
        self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def interrupt(self):
        raise InterruptedError()


class GroupSite(unittest.TestCase):
    sign_in = Transition.sign_in
    tv, kiosk, separate = Transition.tv, Transition.kiosk, Transition.separate
    apply, prepare = Transition.apply, Transition.prepare
    def setUp(self):
        Transition.setUp(self)
        self.apply(self.prepare())
        self.owner = self.sign_in(self.auth)
        self.owner_device = self.device
        self.device = secrets.token_hex(16)
        with self.db:
            self.db.execute("INSERT INTO devices VALUES (?, 'Phone', 'android', randomblob(32), 'management', 'en', 75, 1, 0, 1, NULL)", (self.device,))
        self.client = self.sign_in(self.staff)

    state = test_recipients.RecipientTests.state
    save = test_recipients.RecipientTests.save
    publish = test_recipients.RecipientTests.publish
    add_photo = test_recipients.RecipientTests.add_photo

    def test_lock_switch_revocation_and_expiry(self):
        from kiosk.features.admin.personal import own, notices
        db = self.db
        action = "/admin/sessions/action"
        self.assertEqual(self.client.get("/admin/sessions").status_code, 200)
        self.assertEqual(self.client.get("/admin/screens").status_code, 403)
        self.assertEqual(self.client.post(action, data={"action":"lock"}).status_code, 302)
        self.assertEqual(self.client.get("/admin/login").status_code, 200)
        self.assertEqual(self.client.get("/admin/posts").status_code, 302)
        self.assertEqual(self.client.post(action, data={"action":"unlock","password":"bad"}).status_code, 401)
        self.assertEqual(self.client.post(action, data={"action":"unlock","password":self.staff["password"]}).status_code, 302)
        self.assertEqual(self.client.get("/admin/posts").status_code, 200)
        self.device = self.owner_device
        other = self.sign_in(self.staff)
        self.assertEqual(len(notices(db, 2, self.device)), 1)
        self.assertEqual(len(own(db, 2, self.device)), 2)
        self.client.post(action, data={"action":"lock"})
        locked = next(item for item in own(db,2,self.device) if item["status"] == "locked")
        other.post(action, data={"action":"end","ref":locked["ref"]})
        self.assertEqual(self.client.get("/admin/sessions/status").json["state"], "ended")
        self.client.post(action, data={"action":"unlock","password":self.staff["password"]})
        self.assertEqual(self.client.get("/admin/posts").status_code, 302)
        with db:
            db.execute("UPDATE admin_sessions SET issued_at=issued_at-620,seen_at=seen_at-620")
        self.assertEqual(other.get("/admin/sessions/status").json["state"], "locked")
        other.post(action, data={"action":"switch"})
        self.assertEqual(other.get("/admin/sessions/status").json["state"], "ended")
        other = self.sign_in(self.staff)
        with db:
            db.execute("UPDATE admin_sessions SET issued_at=issued_at-28801")
        self.assertEqual(other.get("/admin/sessions/status").json["state"], "ended")
        self.assertEqual(len(notices(db,2,self.device)), 1)

    def copy(self, source, group, live=True):
        row = self.db.execute("SELECT updated_at,version FROM events JOIN post_access ON id=event_id WHERE id=?", (source,)).fetchone()
        result = self.client.post(f"/admin/posts/{source}/copy", data={"revision":row[1],"group":group,
                                  "baseVersion":row[0],"copy":"publish" if live else "edit"})
        self.assertEqual(result.status_code,302,result.text)
        return int(result.location.split("/")[-2])

    def content(self, device):
        from kiosk.features.devices.sync import display_for, access
        with self.app.test_request_context("/"):
            return display_for(self.db,access(self.db,device))["events"]

    def test_poster_and_shared_media(self):
        from tests.test_post_editor import mp3
        from kiosk.core.media import referenced_media
        worker = self.client
        self.client = self.owner
        self.assertEqual(self.owner.post("/admin/tags/create",data={"name":"Новости"}).status_code,302)
        self.assertEqual(self.owner.post("/admin/tags/create",data={"name":" новости "}).status_code,409)
        item = self.state(1)
        item.update(mode="story",tags=[1])
        item["recipients"]["shared"] = True
        item = self.add_photo(item,1)
        item["frames"][0]["caption"] = "Today"
        item = self.save(item,1,mp3(240),"audio").json
        self.assertEqual(self.publish(item,1).status_code,200)
        original = self.content(self.tv)[0]
        self.assertEqual(original["short_description"],"15:00")
        self.assertEqual(self.content(self.tv),self.content(self.kiosk))
        self.assertEqual(len(self.owner.get("/api/display").json["events"]),1)
        self.client = worker
        self.assertEqual(worker.get("/admin/posts/1/edit").status_code,404)
        key = self.copy(1,3)
        self.assertEqual(self.content(self.separate)[0]["story_audio"],original["story_audio"])
        self.assertEqual(self.content(self.separate)[0]["story_slides"],original["story_slides"])
        self.assertEqual(self.content(self.separate)[0]["tags"],original["tags"])
        self.client = self.owner
        self.copy(1,2)
        self.assertEqual(len(self.content(self.tv)),1)
        item = self.state(1)
        item.update(text="17:00",tags=[])
        self.assertEqual(self.publish(self.save(item,1).json,1).status_code,200)
        self.assertEqual(len(self.content(self.tv)),2)
        self.assertEqual(self.content(self.kiosk)[0]["short_description"],"17:00")
        self.assertEqual(self.content(self.separate)[0]["short_description"],"15:00")
        self.assertEqual(self.owner.post("/admin/posts/1/delete",data={"baseVersion":self.state(1)["baseVersion"]}).status_code,302)
        self.assertEqual(self.owner.get(original["story_audio"]).status_code,404)
        self.assertEqual(len(self.content(self.tv)),1)
        self.assertTrue(all(path.is_file() for path in referenced_media(self.db,self.app.config)))
        self.client = worker
        item = self.state(key)
        item["text"] = "18:00"
        self.assertEqual(self.publish(self.save(item,key).json,key).status_code,200)
        self.assertEqual(self.content(self.separate)[0]["short_description"],"18:00")
        with self.db:
            feeds.move_screen(self.db,self.separate,4)
        self.assertEqual(self.content(self.separate),[])

    def test_public_revision_is_immutable_until_reapproved(self):
        worker = self.client
        self.client = self.owner
        item = self.state(1)
        item["recipients"]["shared"] = True
        self.assertEqual(self.publish(self.save(item,1).json,1).status_code,200)
        with self.db:
            feeds.put(self.db, "work.2", 2)
            self.db.execute("UPDATE post_access SET author_id=1")
        self.client = worker
        item = self.state(1)
        item["text"] = "17:00"
        self.assertEqual(self.publish(self.save(item,1).json,1).status_code,200)
        self.assertEqual([x["short_description"] for x in self.content(self.tv)], ["17:00"])
        self.assertEqual(self.owner.get("/api/events/1").json["event"]["short_description"], "15:00")
        self.assertEqual([e["short_description"] for e in self.owner.get("/api/display").json["events"]], ["15:00"])
        key = feeds.value(self.db, "approved.1")
        self.assertEqual(self.owner.get(f"/admin/posts/{key}/edit").status_code,404)
        self.assertEqual(self.db.execute("SELECT author_id FROM post_access WHERE event_id=1").fetchone()[0],1)
        self.assertEqual(feeds.value(self.db,"editor.1"),"2")
        with self.db:
            feeds.change_openness(self.db,[1],True)
            feeds.change_openness(self.db,[1],False)
        self.assertFalse(self.owner.get("/api/display").json["events"])
        self.assertEqual(self.owner.get("/api/events/1").status_code,404)

    def test_concurrent_drafts_and_explicit_recovery(self):
        with self.db:
            feeds.put(self.db, "work.2", 2)
        worker = self.client
        item = self.state(1)
        item["text"] = "Worker"
        first = self.add_photo(item, 1)
        self.client = self.owner
        second = self.state(1)
        second["text"] = "Owner"
        self.assertEqual(self.publish(self.save(second, 1).json, 1).status_code, 200)
        self.client = worker
        self.assertEqual(self.publish(first, 1).status_code, 409)
        self.assertIn(b"/admin/posts/1/recover", worker.get("/admin/posts/1/edit").data)
        saved = feeds.value(self.db, "conflict.2.1")
        self.assertEqual(worker.get(f"/admin/posts/{saved}/edit").status_code,404)
        self.assertEqual(worker.post("/admin/posts/1/recover", data={"revision":first["revision"]}).status_code,302)
        recovered = self.state(int(saved))
        self.assertEqual(recovered["text"], "Worker")
        self.assertEqual(len(recovered["frames"]), 1)
        self.assertEqual([x["short_description"] for x in self.content(self.tv)], ["Owner"])
        self.assertEqual(self.publish(recovered, int(saved)).status_code, 200)
        self.assertEqual([x["short_description"] for x in self.content(self.tv)], ["Owner", "Worker"])

    def test_defaults_and_device_override_are_independent(self):
        path = "/admin/screens"
        def change(**data):
            self.assertEqual(self.owner.post(path, data=data).status_code,302)
        change(action="defaults",group=1,theme="dark",language="de",volume=23,mode="kiosk")
        change(action="edit",device_id=self.tv,theme="classic",name="A",language="ru",volume=81,mode="tv")
        change(action="move_screen",group=2,device_id=self.tv)
        change(action="defaults",group=2,theme="dark",language="de",volume=18,mode="kiosk")
        from kiosk.features.devices.sync import access
        self.assertEqual(access(self.db,self.tv).theme,"classic")
        self.assertEqual(access(self.db,self.kiosk).theme,"dark")
        self.assertEqual(self.content(self.tv),self.content(self.kiosk))
        self.assertEqual(tuple(self.db.execute("SELECT language,volume,mode FROM devices WHERE id=?",
                                               (self.tv,)).fetchone()),("ru",81,"tv"))

    def test_receipt_scope_and_access(self):
        from kiosk.features.devices.sync import access
        from kiosk.features.devices.receipts import record_report, delivery_totals
        db = self.db
        def confirm(key):
            scope = access(db,key)
            with db:
                db.execute("INSERT OR REPLACE INTO settings VALUES (?,?, 'now')", ("device_sync."+key, "1:"+"a"*64))
                record_report(db,key,scope,dict(applied=1,post=1,error=None,received=1,total=1,free=0),1,current=True)
        confirm(self.tv)
        confirm(self.tv)
        confirm(self.separate)
        self.assertEqual(delivery_totals(db)[1]["applied"],1)
        self.assertEqual(delivery_totals(db)[1]["selected"],2)
        confirm(self.kiosk)
        self.assertEqual(delivery_totals(db)[1]["applied"],2)
        with db:
            feeds.put(db, "work.2", 2)
            db.execute("UPDATE post_access SET author_id=1")
        stale = self.state(1)
        self.assertEqual(self.client.post("/admin/posts/1/toggle",data={"baseVersion":"then"}).status_code,403)
        with db:
            feeds.change_openness(db,[2],True)
        self.assertEqual(self.save(stale,1).status_code,404)
        self.assertEqual(delivery_totals(db)[1]["selected"],1)
        self.assertFalse(self.content(self.kiosk))
        with db:
            feeds.change_openness(db,[1,2,3,4],False)
        self.assertEqual(delivery_totals(db)[1]["selected"],3)

    def test_account_boundaries_and_screen_moves(self):
        admin = {"username":"manager","password":secrets.token_urlsafe(24)}
        path = "/admin/screens"
        self.assertEqual(self.owner.get(path).status_code,200)
        self.assertEqual(self.owner.post(path,data=dict(action="create",group=1,role="admin",**admin)).status_code,302)
        phrases = {self.owner.post(path,data=dict(action="generate")).json["phrase"] for _ in range(4)}
        self.assertEqual(len(phrases),4)
        self.assertTrue(all(term not in str(list(map(tuple,self.db.execute("SELECT key,value FROM settings")))) for term in phrases))
        self.assertEqual(self.owner.post(path,data=dict(action="block",user_id=1)).status_code,400)
        self.assertEqual(self.owner.post(path,data=dict(action="move_screen",group=4,device_id=self.tv)).status_code,302)
        self.assertEqual(feeds.display(self.db,self.tv),4)
        self.assertEqual(self.client.post(path,data=dict(action="revoke",device_id=self.kiosk,confirm="yes")).status_code,403)
        boss = self.sign_in(admin)
        for key in (1,3):
            for action in ("block","delete_account","edit_account"):
                self.assertEqual(boss.post(path,data=dict(action=action,user_id=key,username="unsafe",role="staff",group=0)).status_code,400)
        self.assertEqual(boss.post(path,data=dict(action="delete_account",user_id=2)).status_code,302)
        self.assertEqual(self.client.get("/admin/posts").status_code,302)
        self.assertEqual(boss.get("/admin/posts/1/edit").status_code,200)
