from date_review import configure
import unittest
configure()
suite=unittest.defaultTestLoader.loadTestsFromNames(['batch_candidate.test_'+n for n in ('information_dates','critical_review','lean_catalogue','compact_review')])
result=unittest.TextTestRunner().run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
