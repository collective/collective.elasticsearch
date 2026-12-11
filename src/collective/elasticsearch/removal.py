from collective.elasticsearch import logger
from collective.elasticsearch.manager import CUSTOM_INDEX_NAME_ATTR
from collective.elasticsearch.manager import ElasticSearchManager
from zope.component.hooks import site as current_site

import transaction


def delete_site_index(site, event):
    """A site about to be removed: its index goes once that is committed.

    The index is named after the site's path, so a site added there later
    would use it, with this one's documents. Its settings and catalog go with
    the site, so what to delete is read now. A name set by hand may be every
    site's, and that index stays.
    """
    with current_site(site):
        manager = ElasticSearchManager()
        if not manager.catalog_converted:
            return
        if getattr(manager.catalog, CUSTOM_INDEX_NAME_ATTR, None):
            return
        names = {manager.index_name, manager.real_index_name}
        connection = manager.connection
    transaction.get().addAfterCommitHook(
        _delete_indices, args=(connection, sorted(names))
    )


def _delete_indices(committed, connection, names):
    if not committed:
        return
    # By their own names: an alias can't be deleted as an index, and goes with
    # the index it is for.
    for index in list(connection.indices.get(index=names, ignore_unavailable=True)):
        connection.indices.delete(index=index)
        logger.info("Deleted the index %s with its site", index)
