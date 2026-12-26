"""Remote NAS task model and thin merged TaskService proxy for TaskPage."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from app.models.task import Task, TaskError, TaskStatus

if TYPE_CHECKING:
    from .client import NasClient, NasCluster

NAS_TASK_PREFIX = "nas:"
VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".webm", ".mov", ".flv", ".avi", ".m4v", ".ts"})


def makeNasTaskId(remoteId: str, serverId: str = "") -> str:
    if serverId:
        return f"{NAS_TASK_PREFIX}{serverId}:{remoteId}"
    return f"{NAS_TASK_PREFIX}{remoteId}"


def _parseStatus(raw: Any) -> TaskStatus:
    if isinstance(raw, TaskStatus):
        return raw
    if isinstance(raw, int):
        try:
            return TaskStatus(raw)
        except ValueError:
            return TaskStatus.WAITING
    if isinstance(raw, str):
        key = raw.strip().upper()
        if key in TaskStatus.__members__:
            return TaskStatus[key]
    return TaskStatus.WAITING


def _parseError(raw: Any) -> TaskError | None:
    if raw is None:
        return None
    if isinstance(raw, TaskError):
        return raw
    if isinstance(raw, dict):
        message = str(raw.get("message") or "")
        params = raw.get("params")
        if not message:
            return None
        return TaskError(message, **(params if isinstance(params, dict) else {}))
    text = str(raw).strip()
    return TaskError(text) if text else None


@dataclass(kw_only=True, eq=False)
class NasTask(Task):
    """In-memory mirror of a task running on a remote fnOS/Docker NAS."""

    canEdit: ClassVar[bool] = False
    hasOutputFile: ClassVar[bool] = False
    canSeed: ClassVar[bool] = False

    packId: str = "fnos_pack"
    remoteId: str = ""
    serverId: str = ""
    serverName: str = ""
    nasHost: str = ""
    nasHostname: str = ""
    remotePath: str = ""
    remotePackId: str = ""
    coverUrl: str = ""
    fileCount: int = 0
    selectedFileCount: int = 0
    queueOrder: int | None = None

    _progress: float = field(default=0.0, repr=False)
    _speed: float = field(default=0.0, repr=False)
    _receivedBytes: int = field(default=0, repr=False)
    _canPause: bool = field(default=True, repr=False)
    _remoteError: TaskError | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.remoteId and not self.taskId.startswith(NAS_TASK_PREFIX):
            self.taskId = makeNasTaskId(self.remoteId, self.serverId)
        elif not self.remoteId and self.taskId.startswith(NAS_TASK_PREFIX):
            rest = self.taskId[len(NAS_TASK_PREFIX):]
            if ":" in rest:
                sid, rid = rest.split(":", 1)
                if not self.serverId:
                    self.serverId = sid
                self.remoteId = rid
            else:
                self.remoteId = rest
        if not self.serverName:
            self.serverName = self.nasHostname or self.nasHost
        self.packId = "fnos_pack"
        super().__post_init__()

    @property
    def outputPath(self) -> str:
        if self.remotePath:
            return self.remotePath
        return str(self.outputFolder / self.name)

    @property
    def canPause(self) -> bool:
        return self._canPause

    @property
    def lastError(self) -> TaskError | None:
        return self._remoteError

    @property
    def isCompleted(self) -> bool:
        return self.status == TaskStatus.COMPLETED

    @property
    def isVideo(self) -> bool:
        for candidate in (self.remotePath, self.name):
            if candidate:
                suffix = Path(candidate).suffix.lower()
                if suffix in VIDEO_EXTENSIONS:
                    return True
        return False

    def currentSnapshot(self) -> tuple[float, float, int]:
        return float(self._progress), float(self._speed), int(self._receivedBytes)

    @classmethod
    def fromRemoteDict(
        cls,
        data: dict[str, Any],
        nasHost: str = "",
        nasHostname: str = "",
        *,
        serverId: str = "",
        serverName: str = "",
    ) -> NasTask:
        remoteId = str(data.get("id") or "")
        outputFolderStr = str(data.get("outputFolder") or "")
        remotePath = str(data.get("outputPath") or "")
        task = cls(
            name=str(data.get("name") or remoteId or "download"),
            url=str(data.get("url") or ""),
            packId="fnos_pack",
            taskId=makeNasTaskId(remoteId, serverId),
            remoteId=remoteId,
            serverId=serverId,
            serverName=serverName or nasHostname or nasHost,
            nasHost=nasHost,
            nasHostname=nasHostname,
            remotePath=remotePath,
            remotePackId=str(data.get("packId") or ""),
            coverUrl=str(data.get("coverUrl") or ""),
            status=_parseStatus(data.get("status")),
            createdAt=int(data.get("createdAt") or 0),
            completedAt=int(data.get("completedAt") or 0),
            outputFolder=Path(outputFolderStr) if outputFolderStr else Path("."),
            fileSize=int(data.get("fileSize") or 0),
            category=data.get("categoryId") or None,
            checksums=dict(data.get("checksums") or {}),
            fileCount=int(data.get("fileCount") or 0),
            selectedFileCount=int(data.get("selectedFileCount") or 0),
            queueOrder=data.get("queueOrder"),
            _progress=float(data.get("progress") or 0.0),
            _speed=float(data.get("speed") or 0.0),
            _receivedBytes=int(data.get("received") or 0),
            _canPause=bool(data.get("canPause", True)),
            _remoteError=_parseError(data.get("error")),
        )
        task.isSeeding = bool(data.get("isSeeding", False))
        return task

    def updateFromRemote(self, data: dict[str, Any]) -> bool:
        """Apply a full remote task projection in place. Returns True if visible state changed."""
        changed = False

        if "name" in data and data["name"]:
            newName = str(data["name"])
            if newName != self.name:
                self.setName(newName)
                changed = True
        if "url" in data:
            newUrl = str(data["url"] or "")
            if newUrl != self.url:
                self.url = newUrl
                changed = True
        if "status" in data:
            newStatus = _parseStatus(data["status"])
            if newStatus != self.status:
                self.status = newStatus
                changed = True
        if "fileSize" in data:
            newSize = int(data["fileSize"] or 0)
            if newSize != self.fileSize:
                self.fileSize = newSize
                changed = True
        if "createdAt" in data:
            self.createdAt = int(data["createdAt"] or 0)
        if "completedAt" in data:
            newCompletedAt = int(data["completedAt"] or 0)
            if newCompletedAt != self.completedAt:
                self.completedAt = newCompletedAt
                changed = True
        if "outputFolder" in data and data["outputFolder"]:
            self.outputFolder = Path(str(data["outputFolder"]))
        if "outputPath" in data:
            newPath = str(data["outputPath"] or "")
            if newPath != self.remotePath:
                self.remotePath = newPath
                changed = True
        if "categoryId" in data:
            newCat = data["categoryId"] or None
            if newCat != self.category:
                self.category = newCat
                changed = True
        if "packId" in data:
            self.remotePackId = str(data["packId"] or "")
        if "coverUrl" in data:
            self.coverUrl = str(data["coverUrl"] or "")
        if "fileCount" in data:
            self.fileCount = int(data["fileCount"] or 0)
        if "selectedFileCount" in data:
            self.selectedFileCount = int(data["selectedFileCount"] or 0)
        if "queueOrder" in data:
            self.queueOrder = data["queueOrder"]
        if "canPause" in data:
            self._canPause = bool(data["canPause"])
        if "isSeeding" in data:
            newSeeding = bool(data["isSeeding"])
            if newSeeding != self.isSeeding:
                self.isSeeding = newSeeding
                changed = True
        if "checksums" in data and isinstance(data["checksums"], dict):
            self.checksums = dict(data["checksums"])
        if "error" in data:
            newErr = _parseError(data["error"])
            if (newErr is None) != (self._remoteError is None) or (
                newErr is not None and str(newErr) != str(self._remoteError)
            ):
                self._remoteError = newErr
                changed = True

        if self.updateProgress(data):
            changed = True
        return changed

    def updateProgress(self, data: dict[str, Any]) -> bool:
        """Apply incremental progress update from `taskProgress` push."""
        changed = False
        if "progress" in data:
            val = float(data["progress"] or 0.0)
            if val != self._progress:
                self._progress = val
                changed = True
        if "speed" in data:
            val = float(data["speed"] or 0.0)
            if val != self._speed:
                self._speed = val
                changed = True
        if "received" in data:
            val = int(data["received"] or 0)
            if val != self._receivedBytes:
                self._receivedBytes = val
                changed = True
        if "fileSize" in data:
            val = int(data["fileSize"] or 0)
            if val != self.fileSize:
                self.fileSize = val
                changed = True
        if "status" in data:
            newStatus = _parseStatus(data["status"])
            if newStatus != self.status:
                self.status = newStatus
                changed = True
        if "isSeeding" in data:
            newSeeding = bool(data["isSeeding"])
            if newSeeding != self.isSeeding:
                self.isSeeding = newSeeding
                changed = True
        if "canPause" in data:
            self._canPause = bool(data["canPause"])
        if "error" in data:
            newErr = _parseError(data["error"])
            if (newErr is None) != (self._remoteError is None) or (
                newErr is not None and str(newErr) != str(self._remoteError)
            ):
                self._remoteError = newErr
                changed = True
        return changed


class MergedTaskServiceProxy:
    """Thin proxy wrapping local TaskService + NasCluster (or single NasClient) for TaskPage."""

    def __init__(self, localService: Any, nasSource: NasCluster | NasClient) -> None:
        self._local = localService
        self._nas = nasSource

    @property
    def localService(self) -> Any:
        return self._local

    @property
    def nasCluster(self) -> Any:
        return self._nas

    @property
    def nasClient(self) -> Any:
        return self._nas.activeClient if hasattr(self._nas, "activeClient") else self._nas

    def _clientFor(self, task: NasTask) -> NasClient | None:
        if hasattr(self._nas, "clientById"):
            client = self._nas.clientById(task.serverId) if task.serverId else None
            return client or self._nas.activeClient
        return self._nas

    def _connectedClients(self) -> list[NasClient]:
        if hasattr(self._nas, "connectedClients"):
            return list(self._nas.connectedClients)
        return [self._nas] if getattr(self._nas, "isConnected", False) else []

    @property
    def tasks(self) -> list[Task]:
        return [*self._local.tasks, *self._nas.tasks]

    def taskById(self, taskId: str) -> Task | None:
        if isinstance(taskId, str) and taskId.startswith(NAS_TASK_PREFIX):
            return self._nas.taskById(taskId)
        return self._local.taskById(taskId)

    def pause(self, task: Task) -> None:
        if isinstance(task, NasTask):
            client = self._clientFor(task)
            if client is not None:
                client.runAsync(client.pauseTask(task.remoteId))
            return
        self._local.pause(task)

    def start(self, task: Task) -> None:
        if isinstance(task, NasTask):
            client = self._clientFor(task)
            if client is not None:
                client.runAsync(client.resumeTask(task.remoteId))
            return
        self._local.start(task)

    def delete(self, task: Task, shouldDeleteFiles: bool = False) -> None:
        if isinstance(task, NasTask):
            client = self._clientFor(task)
            if client is not None:
                client.runAsync(client.deleteTask(task.remoteId, deleteFile=shouldDeleteFiles))
            return
        self._local.delete(task, shouldDeleteFiles)

    def redownload(self, task: Task) -> None:
        if isinstance(task, NasTask):
            client = self._clientFor(task)
            if client is not None:
                client.runAsync(client.redownloadTask(task.remoteId))
            return
        self._local.redownload(task)

    def pauseAll(self) -> None:
        self._local.pauseAll()
        for client in self._connectedClients():
            client.runAsync(client.rpc("pauseAll"))

    def startAll(self) -> None:
        self._local.startAll()
        for client in self._connectedClients():
            client.runAsync(client.rpc("resumeAll"))

    resumeAll = startAll

    def startSeeding(self, task: Task) -> None:
        if isinstance(task, NasTask):
            client = self._clientFor(task)
            if client is not None:
                client.runAsync(client.rpc("startSeeding", task.remoteId))
            return
        self._local.startSeeding(task)

    def stopSeeding(self, task: Task) -> None:
        if isinstance(task, NasTask):
            client = self._clientFor(task)
            if client is not None:
                client.runAsync(client.rpc("stopSeeding", task.remoteId))
            return
        self._local.stopSeeding(task)

    def checksumProgress(self, task: Task) -> int | None:
        if isinstance(task, NasTask):
            return None
        return self._local.checksumProgress(task)

    def startChecksum(self, task: Task, algorithm: str) -> None:
        if isinstance(task, NasTask):
            return
        self._local.startChecksum(task, algorithm)

    def cancelChecksum(self, task: Task) -> None:
        if isinstance(task, NasTask):
            return
        self._local.cancelChecksum(task)

    def setCategory(self, task: Task, categoryId: str) -> None:
        if isinstance(task, NasTask):
            client = self._clientFor(task)
            if client is not None:
                client.runAsync(client.rpc("setTaskCategory", json.dumps([task.remoteId]), categoryId))
            return
        self._local.setCategory(task, categoryId)

    def moveToFront(self, taskIds: list[str]) -> None:
        localIds: list[str] = []
        byClient: dict[int, tuple[NasClient, list[str]]] = {}
        for tid in taskIds:
            if isinstance(tid, str) and tid.startswith(NAS_TASK_PREFIX):
                task = self._nas.taskById(tid)
                if isinstance(task, NasTask):
                    client = self._clientFor(task)
                    if client is not None and client.isConnected:
                        byClient.setdefault(id(client), (client, []))[1].append(task.remoteId)
            else:
                localIds.append(tid)
        if localIds:
            self._local.moveToFront(localIds)
        for client, remoteIds in byClient.values():
            client.runAsync(client.rpc("moveToFront", json.dumps(remoteIds)))

    def waitingOrder(self) -> list[str]:
        order = list(self._local.waitingOrder())
        nasWaiting = sorted(
            (t for t in self._nas.tasks if t.queueOrder is not None),
            key=lambda t: t.queueOrder if t.queueOrder is not None else 0,
        )
        order.extend(t.taskId for t in nasWaiting)
        return order

    def updateSelection(self, task: Task, selectedIndexes: set[int]) -> None:
        if isinstance(task, NasTask):
            return
        self._local.updateSelection(task, selectedIndexes)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._local, name)
