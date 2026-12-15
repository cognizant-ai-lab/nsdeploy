import unittest

from nsdeploy.bundle.cruse_directive import CruseDirective


class TestCruseDirective(unittest.TestCase):
    """
    Tests the CRUSE directive text that deployed agents receive.
    """

    def test_directive_describes_the_cruse_ui_block(self) -> None:
        """
        Check that the directive names the generative-UI protocol and its fenced block.
        """
        text: str = CruseDirective.build()
        self.assertTrue(text.startswith("GENERATIVE UI (CRUSE):"))
        self.assertIn("```cruse-ui", text)
        self.assertTrue(text.endswith("\n"))
