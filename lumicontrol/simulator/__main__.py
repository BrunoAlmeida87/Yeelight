"""Executa lâmpadas simuladas de forma independente.

Exemplo: ``python -m lumicontrol.simulator --count 4 --udp-port 19820``
Depois, no config.toml do LumiControl, adicione em [yeelight]:
``unicast_targets = [["127.0.0.1", 19820]]``
"""

import argparse
import asyncio
import logging

from .bulb import SimulatorHub


async def _main(args: argparse.Namespace) -> None:
    hub = SimulatorHub(count=args.count, host=args.host, udp_port=args.udp_port, seed=args.seed)
    await hub.start()
    print(f"Simulador: {len(hub.bulbs)} lâmpadas SIMULADAS. Descoberta UDP em {hub.host}:{hub.udp_port}")
    for b in hub.bulbs:
        print(f"  {b.name:<14} {b.model:<10} id={b.id} tcp={b.host}:{b.port}")
    try:
        await asyncio.Event().wait()
    finally:
        await hub.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulador de lâmpadas Yeelight (LumiControl)")
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--udp-port", type=int, default=19820)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(_main(args))
    except KeyboardInterrupt:
        pass


main()
