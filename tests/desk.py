"""Temporary SQL evidence store with one verified and one conditional launch."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from domain import advisories, search, seed
from runtime.storage import connect


class DeskTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name)/"field.sqlite"
        self.conn = connect(self.database)
        self.addCleanup(self.conn.close)
        seed.seed(self.conn)
        self.conn.commit()

    def locate(self,**options):
        return search.find(self.conn,seed.query(**options))

    def issue(self,**options):
        return advisories.issue(self.conn,seed.query(ramp="R-LANTERN",**options))

    def recheck(self,record,at):
        return advisories.inspect(self.conn,{"advisory":record["advisory"],"as_of":seed.instant(at)})
