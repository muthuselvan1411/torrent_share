"""Toy JSON-over-UDP DHT for LAN discovery."""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple


@dataclass
class NodeInfo:
    node_id: str
    ip: str
    port: int
    last_seen: float


class MiniDHTProtocol(asyncio.DatagramProtocol):
    def __init__(self, node: "DHTNode") -> None:
        self.node = node

    def datagram_received(self, data: bytes, addr: Tuple[str, int]) -> None:
        asyncio.create_task(self.node.handle_message(data, addr))


class DHTNode:
    def __init__(self, host: str = "0.0.0.0", port: int = 0) -> None:
        self.host = host
        self.port = port
        self.node_id = secrets.token_hex(8)
        self.transport: Optional[asyncio.DatagramTransport] = None
        self.store: Dict[str, Set[Tuple[str, int]]] = {}
        self.nodes: Dict[str, NodeInfo] = {}
        self.pending: Dict[str, asyncio.Future] = {}

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.transport, _ = await loop.create_datagram_endpoint(
            lambda: MiniDHTProtocol(self), local_addr=(self.host, self.port)
        )
        if self.transport:
            self.port = self.transport.get_extra_info("sockname")[1]

    def stop(self) -> None:
        if self.transport:
            self.transport.close()

    async def handle_message(self, data: bytes, addr: Tuple[str, int]) -> None:
        try:
            message = json.loads(data.decode("utf-8"))
        except json.JSONDecodeError:
            return
        msg_type = message.get("type")
        if msg_type == "HELLO":
            node_id = message.get("node_id")
            port = int(message.get("port"))
            self.nodes[node_id] = NodeInfo(node_id, addr[0], port, time.time())
            await self._send(
                addr, {"type": "NODES", "nodes": [self._node_to_dict(n) for n in self.nodes.values()]}
            )
        elif msg_type == "STORE":
            info_hash = message.get("info_hash")
            ip = message.get("ip")
            port = int(message.get("port"))
            peers = self.store.setdefault(info_hash, set())
            peers.add((ip, port))
        elif msg_type == "FIND_VALUE":
            info_hash = message.get("info_hash")
            request_id = message.get("request_id")
            result = [
                {"ip": ip, "port": port}
                for (ip, port) in self.store.get(info_hash, set())
            ]
            await self._send(addr, {"type": "VALUE", "info_hash": info_hash, "peers": result, "request_id": request_id})
        elif msg_type == "VALUE":
            request_id = message.get("request_id")
            fut = self.pending.pop(request_id, None)
            if fut and not fut.done():
                fut.set_result(message.get("peers", []))
        elif msg_type == "NODES":
            for node in message.get("nodes", []):
                node_id = node.get("node_id")
                if node_id and node_id != self.node_id:
                    self.nodes[node_id] = NodeInfo(node_id, node["ip"], node["port"], time.time())

    async def _send(self, addr: Tuple[str, int], message: dict) -> None:
        if not self.transport:
            return
        self.transport.sendto(json.dumps(message).encode("utf-8"), addr)

    async def announce_peer(self, info_hash: str, ip: str, port: int) -> None:
        self.store.setdefault(info_hash, set()).add((ip, port))
        for node in self.nodes.values():
            await self._send((node.ip, node.port), {"type": "STORE", "info_hash": info_hash, "ip": ip, "port": port})

    async def find_peers(self, info_hash: str, timeout: float = 2.0) -> List[Tuple[str, int]]:
        local = list(self.store.get(info_hash, set()))
        if local:
            return local
        request_id = secrets.token_hex(6)
        fut = asyncio.get_running_loop().create_future()
        self.pending[request_id] = fut
        for node in self.nodes.values():
            await self._send(
                (node.ip, node.port),
                {"type": "FIND_VALUE", "info_hash": info_hash, "request_id": request_id},
            )
        try:
            peers = await asyncio.wait_for(fut, timeout=timeout)
            return [(peer["ip"], peer["port"]) for peer in peers]
        except asyncio.TimeoutError:
            return []
        finally:
            self.pending.pop(request_id, None)

    async def send_hello(self, target_ip: str, target_port: int) -> None:
        await self._send((target_ip, target_port), {"type": "HELLO", "node_id": self.node_id, "port": self.port})

    def _node_to_dict(self, node: NodeInfo) -> dict:
        return {"node_id": node.node_id, "ip": node.ip, "port": node.port}
