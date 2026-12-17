from collective.elasticsearch.testing import ElasticSearch_FUNCTIONAL_TESTING
from collective.elasticsearch.testing import ElasticSearch_REDIS_TESTING
from collective.elasticsearch.tests import BaseFunctionalTest
from collective.elasticsearch.utils import get_settings
from collective.elasticsearch.utils import getESOnlyIndexes
from collective.elasticsearch.utils import getUID
from parameterized import parameterized_class
from plone import api
from plone.app.contentrules.actions.move import MoveAction
from plone.app.contentrules.tests.dummy import DummyEvent
from plone.app.testing import login
from plone.app.testing import TEST_USER_PASSWORD
from plone.contentrules.rule.interfaces import IExecutable
from Products.CMFCore.indexing import processQueue
from zope.component import getMultiAdapter


@parameterized_class(
    [
        {"layer": ElasticSearch_FUNCTIONAL_TESTING},
        {"layer": ElasticSearch_REDIS_TESTING},
    ]
)
class TestQueueProcessor(BaseFunctionalTest):
    def test_has_right_brain_data(self):
        processor = self.get_processor()
        current_length = len(self.catalog._catalog.uids)
        obj = api.content.create(self.portal, "Event", "event", title="Some Event")
        uuid = getUID(obj)
        self.assertEqual(current_length + 1, len(self.catalog._catalog.uids))
        processQueue()
        actions = processor.actions
        self.assertIn(uuid, actions.index)
        self.portal.manage_delObjects(["event"])
        # uid not actually removed until this if catalog optimized
        processQueue()
        actions = processor.actions
        self.assertNotIn(uuid, actions.index)
        self.assertEqual(current_length, len(self.catalog._catalog.uids))
        self.assertIn(uuid, actions.unindex)

    def test_rename_object(self):
        processor = self.get_processor()
        current_length = len(self.catalog._catalog.uids)
        obj = api.content.create(self.portal, "Event", "event1", title="Some Event")
        obj_uid = getUID(obj)
        self.assertEqual(current_length + 1, len(self.catalog._catalog.uids))
        api.content.rename(self.portal.event1, new_id="event2")
        self.assertIn(obj_uid, processor.actions.index)
        self.assertNotIn(obj_uid, processor.actions.unindex)

    def test_delete_object(self):
        processor = self.get_processor()
        obj = api.content.create(
            self.portal, "Event", "event_to_delete", title="Some Event"
        )
        obj_uid = getUID(obj)
        self.portal.manage_delObjects(["event_to_delete"])
        processQueue()
        self.assertIn(obj_uid, processor.actions.unindex)

    def test_moved_content(self):
        """content moved by content rules should remove the original catalog
        entry
        """
        processor = self.get_processor()
        target = api.content.create(container=self.portal, type="Folder", id="target")
        source = api.content.create(container=self.portal, type="Folder", id="source")
        e = MoveAction()
        e.target_folder = "/target"

        obj = api.content.create(container=source, type="Document", id="doc")
        obj_uid = getUID(obj)
        ex = getMultiAdapter((target, e, DummyEvent(obj)), IExecutable)
        self.assertEqual(True, ex())
        self.assertIn(obj_uid, processor.actions.index)

    def test_index_even_if_access_to_obj_might_be_restricted(self):
        processor = self.get_processor()
        user = api.user.create(
            username="worker",
            email="ordinary_person@example.com",
            password=TEST_USER_PASSWORD,
            roles=("Member",),
        )

        folder = api.content.create(self.portal, "Folder", "folder1", title="A folder")
        folder.manage_permission(
            "Access contents information", roles=["Manager"], acquire=False
        )
        obj = api.content.create(folder, "Event", "event1", title="Some Event")

        login(self.portal, user.getId())
        obj.reindexObject()
        processQueue()
        self.assertIn(obj.UID(), processor.actions.index)

    def test_es_only_index_does_not_acquire_value_from_parent(self):
        get_settings().es_only_indexes = getESOnlyIndexes() | {"search_words"}
        processor = self.get_processor()
        folder = api.content.create(self.portal, "Folder", "folder1", title="Folder")
        folder.search_words = ["lorem", "ipsum"]
        document = api.content.create(folder, "Document", "doc1", title="Document")

        self.assertEqual(
            ["lorem", "ipsum"],
            processor.get_data_for_es(getUID(folder))["search_words"],
            "The folder must index its own search_words",
        )
        self.assertIsNone(
            processor.get_data_for_es(getUID(document))["search_words"],
            "The document must not index search_words acquired from its folder",
        )


@parameterized_class(
    [
        {"layer": ElasticSearch_FUNCTIONAL_TESTING},
        {"layer": ElasticSearch_REDIS_TESTING},
    ]
)
class TestMoveReindex(BaseFunctionalTest):
    def setUp(self):
        super().setUp()
        # Content on the Plone Site
        site_documents = []
        for idx in range(10):
            content = api.content.create(
                self.portal, "Document", f"document-{idx}", title=f"Page {idx}"
            )
            site_documents.append((content.id, getUID(content)))
        self.folder = api.content.create(
            container=self.portal, type="Folder", id="folder"
        )
        folder_documents = []
        for idx in range(10):
            content = api.content.create(
                self.folder, "Event", f"event-{idx}", title=f"Event {idx}"
            )
            folder_documents.append((content.id, getUID(content)))

        self.site_docs = site_documents
        self.folder_docs = folder_documents
        self.commit(wait=1)

    def test_change_position_site(self):
        processor = self.get_processor()
        portal = self.portal
        # Move last object to top
        doc_id, doc_uuid = self.site_docs[-1]
        portal.moveObjectsToTop(doc_id)
        processQueue()
        self.assertIn(doc_uuid, processor.actions.reindex)
        # Only reindex getObjPositionInParent
        idxs = list(processor.actions.reindex[doc_uuid].keys())
        self.assertEqual(len(idxs), 1)
        self.assertEqual(idxs[0], "getObjPositionInParent")

    def test_change_position_folder(self):
        processor = self.get_processor()
        folder = self.folder
        # Move last object to top
        doc_id, doc_uuid = self.folder_docs[-1]
        folder.moveObjectsToTop(doc_id)
        processQueue()
        self.assertIn(doc_uuid, processor.actions.reindex)
        # Only reindex getObjPositionInParent
        idxs = list(processor.actions.reindex[doc_uuid].keys())
        self.assertEqual(len(idxs), 1)
        self.assertEqual(idxs[0], "getObjPositionInParent")


@parameterized_class(
    [
        {"layer": ElasticSearch_FUNCTIONAL_TESTING},
        {"layer": ElasticSearch_REDIS_TESTING},
    ]
)
class TestRemoveIndexFromCatalog(BaseFunctionalTest):
    def setUp(self):
        super().setUp()
        # Create a content with the word fancy
        self.document = api.content.create(
            container=self.portal,
            type="Document",
            id="a-document",
            title="A Fancy Title",
        )
        # Force indexing in ES
        self.commit(wait=1)
        # Now delete the index from the catalog
        zcatalog = self.catalog._catalog
        # Delete indexes that should be only in ES
        idxs = getESOnlyIndexes()
        for idx in idxs:
            zcatalog.delIndex(idx)
        self.commit()

    def test_reindex_object(self):
        processor = self.get_processor()
        document = self.document
        document.title = "Common title"
        document.reindexObject(idxs=["SearchableText", "Title"])
        processQueue()
        actions = processor.actions
        uid = getUID(document)
        self.assertIn(uid, actions.reindex)
        self.assertIn("SearchableText", actions.reindex[uid])

        if self.layer == ElasticSearch_FUNCTIONAL_TESTING:
            self.assertIn("Common", actions.reindex[uid]["SearchableText"])
            self.assertIn("Title", actions.reindex[uid])
            self.assertIn("Common", actions.reindex[uid]["Title"])
        if self.layer == ElasticSearch_REDIS_TESTING:
            # There is a slight change in the API for redis. We do no extract
            # any data at this time.
            self.assertIsNone(actions.reindex[uid]["Title"])
            self.assertIsNone(actions.reindex[uid]["SearchableText"])
