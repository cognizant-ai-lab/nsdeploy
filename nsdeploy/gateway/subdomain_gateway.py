import argparse
import functools
from http.server import ThreadingHTTPServer
from typing import Callable
from typing import Dict
from typing import List
from typing import Mapping
from typing import Optional

from nsdeploy.gateway.gateway_handler import GatewayHandler
from nsdeploy.gateway.gateway_routes import GatewayRoutes


class SubdomainGateway:
    """
    Host-based gateway that exposes many nsdeploy sites through one TCP port.

    Each site runs on its own loopback backend. The gateway listens on one port and sends each
    request to the backend whose network owns the subdomain in the Host header, so
    `alpha.agents.example.com` and `beta.agents.example.com` share the port.
    """

    @staticmethod
    def make_handler(base_domain: str, routes: Mapping[str, str]) -> Callable[..., GatewayHandler]:
        """
        Build the request handler factory for an HTTP server.

        :param base_domain: The shared domain suffix.
        :param routes: The mapping of subdomain label to backend origin.
        :return: A callable that the server uses as its request handler class.
        :raises ValueError: If the base domain is invalid.
        """
        table: GatewayRoutes = GatewayRoutes(base_domain, routes)
        return functools.partial(GatewayHandler, routes=table)

    @staticmethod
    def run_command(argv: Optional[List[str]] = None) -> int:
        """
        Run the `nsdeploy gateway` subcommand until interrupted.

        :param argv: The subcommand arguments, or None to read sys.argv.
        :return: The process exit code.
        """
        parser: argparse.ArgumentParser = argparse.ArgumentParser(
            prog="nsdeploy gateway",
            description="Expose multiple loopback nsdeploy sites through one host-routed port.",
        )
        parser.add_argument("--base-domain", required=True,
                            help="shared domain suffix, for example agents.example.com or localhost")
        parser.add_argument("--route", action="append", default=[], metavar="NETWORK=URL",
                            help="network and loopback backend origin (repeatable)")
        parser.add_argument("--bind", default="127.0.0.1", help="listen address (default 127.0.0.1)")
        parser.add_argument("--port", type=int, default=8080, help="single gateway port (default 8080)")
        args: argparse.Namespace = parser.parse_args(argv)
        table: Optional[GatewayRoutes] = None
        parsed_routes: Dict[str, str] = {}
        try:
            parsed_routes = GatewayRoutes.parse(args.route)
            table = GatewayRoutes(args.base_domain, parsed_routes)
        except ValueError as exc:
            message: str = str(exc)
            # Exits the process with a usage message.
            parser.error(message)

        domain: str = table.get_domain()
        table_routes: Dict[str, str] = table.get_routes()
        handler: Callable[..., GatewayHandler] = SubdomainGateway.make_handler(domain, table_routes)
        server: ThreadingHTTPServer = ThreadingHTTPServer((args.bind, args.port), handler)
        print(f"\n🌐  nsdeploy subdomain gateway: http://{args.bind}:{args.port}")
        routes: Dict[str, str] = table.get_routes()
        slug: str
        # List each route in label order, so the banner reads the same on every start.
        for slug in sorted(routes):
            print(f"    {slug}.{table.get_domain()}  →  {routes.get(slug)}")
        print("    Ctrl-C to stop.\n")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
