from collective.elasticsearch import utils
from collective.elasticsearch.manager import CUSTOM_INDEX_NAME_ATTR
from collective.elasticsearch.manager import ElasticSearchManager
from collective.elasticsearch.tests import BaseFunctionalTest
from plone import api
from plone.app.testing import applyProfile
from plone.app.testing import login
from plone.app.testing import logout
from plone.app.testing import SITE_OWNER_NAME
from Products.CMFPlone.factory import addPloneSite
from zope.component.hooks import setSite
from zope.component.hooks import site as current_site

import transaction


class TestRemoveSite(BaseFunctionalTest):
    """A site's index is named after the site's path: left behind, the next
    site at that path would use it, with the removed site's documents."""

    index = "doomed-portal_catalog"

    def setUp(self):
        super().setUp()
        # The site's owner is a user of the root, as whoever deletes a site is.
        login(self.app, SITE_OWNER_NAME)

    def tearDown(self):
        transaction.abort()
        if "doomed" in self.app:
            self.app.manage_delObjects(["doomed"])
            transaction.commit()
        for index in self.indices():
            self.es.connection.indices.delete(index=index)
        logout()
        super().tearDown()

    def indices(self):
        return sorted(
            self.es.connection.indices.get(
                index=f"{self.index}*", allow_no_indices=True
            )
        )

    def add_site(self, rebuild=False):
        site = addPloneSite(self.app, "doomed", setup_content=False)
        # addPloneSite leaves the new site as the current one.
        setSite(self.portal)
        with current_site(site):
            applyProfile(site, "plone.app.contenttypes:default")
            applyProfile(site, "collective.elasticsearch:default")
            settings = utils.get_settings()
            settings.sniffer_timeout = 0.0
            settings.enabled = True
            manager = ElasticSearchManager()
            manager._convert_catalog_to_elastic()
            if rebuild:
                api.portal.get_tool("portal_catalog").manage_catalogRebuild()
            api.content.create(site, "Document", "page", title="A page")
            transaction.commit()
            manager.flush_indices()
        return site

    def test_the_index_goes_with_the_site(self):
        self.add_site()
        self.assertEqual(self.indices(), [self.index])
        self.app.manage_delObjects(["doomed"])
        transaction.commit()
        self.assertEqual(self.indices(), [])

    def test_a_rebuilt_index_goes_with_its_alias(self):
        self.add_site(rebuild=True)
        self.assertEqual(self.indices(), [f"{self.index}_1"])
        self.app.manage_delObjects(["doomed"])
        transaction.commit()
        self.assertEqual(self.indices(), [])
        self.assertFalse(self.es.connection.indices.exists_alias(name=self.index))

    def test_the_index_goes_with_a_site_that_has_elasticsearch_off(self):
        site = self.add_site()
        with current_site(site):
            utils.get_settings().enabled = False
        transaction.commit()
        self.app.manage_delObjects(["doomed"])
        transaction.commit()
        self.assertEqual(self.indices(), [])

    def test_the_index_stays_when_the_removal_is_not_committed(self):
        self.add_site()
        self.app.manage_delObjects(["doomed"])
        transaction.abort()
        self.assertIn("doomed", self.app)
        self.assertEqual(self.indices(), [self.index])

    def test_an_index_named_by_hand_stays(self):
        """The name may be set for every site at once (docs/config.rst)."""
        site = self.add_site()
        setattr(site.portal_catalog, CUSTOM_INDEX_NAME_ATTR, "plone-test-index")
        transaction.commit()
        self.app.manage_delObjects(["doomed"])
        transaction.commit()
        self.assertTrue(self.es.connection.indices.exists(index="plone-test-index"))

    def test_another_site_keeps_its_index(self):
        self.add_site()
        self.app.manage_delObjects(["doomed"])
        transaction.commit()
        self.assertTrue(self.es.connection.indices.exists(index="plone-test-index"))
