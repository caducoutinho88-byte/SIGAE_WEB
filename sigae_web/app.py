#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SIGAE WEB - simulador acadêmico de gerenciamento de atendimentos.

Executar com: python app.py
Abrir em: http://127.0.0.1:8000

As estruturas centrais (tabela hash, lista encadeada, árvore AVL e heaps
binários indexados) são implementadas neste arquivo, sem dict/Map/heapq
como substitutos dessas estruturas.
"""

from __future__ import annotations

import html
import json
import os
import threading
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Iterator, Optional, Any
from urllib.parse import parse_qs, urlencode, urlparse


# -----------------------------------------------------------------------------
# Constantes e utilitários
# -----------------------------------------------------------------------------

RISK_LABELS = {
    1: "Emergência",
    2: "Muito urgente",
    3: "Urgente",
    4: "Pouco urgente",
    5: "Não urgente",
}

PATIENT_WAITING = "Aguardando"
PATIENT_IN_SERVICE = "Em atendimento"
PATIENT_COMPLETED = "Concluído"
PATIENT_CANCELLED = "Cancelado"

DOCTOR_AVAILABLE = "Disponível"
DOCTOR_IN_SERVICE = "Em atendimento"
DOCTOR_UNAVAILABLE = "Indisponível"

DATA_FILE = Path(__file__).with_name("sigae_data.json")


def now_local() -> datetime:
    """Data/hora local com fuso horário, para manter os registros consistentes."""
    return datetime.now().astimezone()


def safe_text(value: Any) -> str:
    return html.escape(str(value), quote=True)


def format_datetime(value: Optional[datetime]) -> str:
    return value.strftime("%d/%m/%Y %H:%M:%S") if value else "—"


def patient_status_class(status: str) -> str:
    return {
        PATIENT_WAITING: "waiting",
        PATIENT_IN_SERVICE: "busy",
        PATIENT_COMPLETED: "done",
        PATIENT_CANCELLED: "cancelled",
    }.get(status, "muted")


def doctor_status_class(status: str) -> str:
    return {
        DOCTOR_AVAILABLE: "available",
        DOCTOR_IN_SERVICE: "busy",
        DOCTOR_UNAVAILABLE: "unavailable",
    }.get(status, "muted")


# -----------------------------------------------------------------------------
# Tabela hash com encadeamento separado
# Busca de paciente/médico por ID: O(1) esperado; O(n) no pior caso.
# -----------------------------------------------------------------------------

class _HashNode:
    __slots__ = ("key", "value", "next")

    def __init__(self, key: int, value: Any, next_node: Optional["_HashNode"] = None):
        self.key = key
        self.value = value
        self.next = next_node


class HashTable:
    """Tabela hash própria, com listas encadeadas nos buckets e redimensionamento."""

    def __init__(self, capacity: int = 17):
        self.capacity = max(5, capacity)
        self.buckets: list[Optional[_HashNode]] = [None] * self.capacity
        self.size = 0

    def _index(self, key: int) -> int:
        return (hash(key) & 0x7FFFFFFF) % self.capacity

    def get(self, key: int) -> Any:
        node = self.buckets[self._index(key)]
        while node is not None:
            if node.key == key:
                return node.value
            node = node.next
        return None

    def put(self, key: int, value: Any) -> None:
        index = self._index(key)
        node = self.buckets[index]
        while node is not None:
            if node.key == key:
                node.value = value
                return
            node = node.next
        self.buckets[index] = _HashNode(key, value, self.buckets[index])
        self.size += 1
        if self.size / self.capacity > 0.75:
            self._resize(self.capacity * 2 + 1)

    def remove(self, key: int) -> Any:
        index = self._index(key)
        previous = None
        node = self.buckets[index]
        while node is not None:
            if node.key == key:
                if previous is None:
                    self.buckets[index] = node.next
                else:
                    previous.next = node.next
                self.size -= 1
                return node.value
            previous, node = node, node.next
        return None

    def _resize(self, new_capacity: int) -> None:
        old_buckets = self.buckets
        self.capacity = new_capacity
        self.buckets = [None] * self.capacity
        old_size = self.size
        self.size = 0
        for head in old_buckets:
            node = head
            while node is not None:
                self.put(node.key, node.value)
                node = node.next
        # O redimensionamento preserva exatamente a quantidade de elementos.
        assert self.size == old_size

    def values(self) -> Iterator[Any]:
        for head in self.buckets:
            node = head
            while node is not None:
                yield node.value
                node = node.next


# -----------------------------------------------------------------------------
# Lista simplesmente encadeada para manter a ordem de cadastro dos médicos
# Percorrer todos os médicos: O(d); inserção no final: O(1).
# -----------------------------------------------------------------------------

class _ListNode:
    __slots__ = ("value", "next")

    def __init__(self, value: Any):
        self.value = value
        self.next: Optional["_ListNode"] = None


class LinkedList:
    def __init__(self):
        self.head: Optional[_ListNode] = None
        self.tail: Optional[_ListNode] = None
        self.size = 0

    def append(self, value: Any) -> None:
        node = _ListNode(value)
        if self.tail is None:
            self.head = self.tail = node
        else:
            self.tail.next = node
            self.tail = node
        self.size += 1

    def __iter__(self) -> Iterator[Any]:
        node = self.head
        while node is not None:
            yield node.value
            node = node.next


# -----------------------------------------------------------------------------
# Árvore AVL para manter histórico em ordem cronológica de chegada
# Inserção e busca por chave: O(log n) no pior caso; percurso completo: O(n).
# -----------------------------------------------------------------------------

class _AVLNode:
    __slots__ = ("key", "value", "left", "right", "height")

    def __init__(self, key: tuple[datetime, int], value: Any):
        self.key = key
        self.value = value
        self.left: Optional["_AVLNode"] = None
        self.right: Optional["_AVLNode"] = None
        self.height = 1


class AVLTree:
    def __init__(self):
        self.root: Optional[_AVLNode] = None
        self.size = 0

    @staticmethod
    def _height(node: Optional[_AVLNode]) -> int:
        return node.height if node else 0

    def _update_height(self, node: _AVLNode) -> None:
        node.height = 1 + max(self._height(node.left), self._height(node.right))

    def _balance(self, node: _AVLNode) -> int:
        return self._height(node.left) - self._height(node.right)

    def _rotate_right(self, y: _AVLNode) -> _AVLNode:
        x = y.left
        assert x is not None
        middle = x.right
        x.right = y
        y.left = middle
        self._update_height(y)
        self._update_height(x)
        return x

    def _rotate_left(self, x: _AVLNode) -> _AVLNode:
        y = x.right
        assert y is not None
        middle = y.left
        y.left = x
        x.right = middle
        self._update_height(x)
        self._update_height(y)
        return y

    def insert(self, key: tuple[datetime, int], value: Any) -> None:
        self.root = self._insert(self.root, key, value)

    def _insert(self, node: Optional[_AVLNode], key: tuple[datetime, int], value: Any) -> _AVLNode:
        if node is None:
            self.size += 1
            return _AVLNode(key, value)
        if key < node.key:
            node.left = self._insert(node.left, key, value)
        elif key > node.key:
            node.right = self._insert(node.right, key, value)
        else:
            node.value = value
            return node

        self._update_height(node)
        balance = self._balance(node)

        # Caso esquerda-esquerda
        if balance > 1 and key < node.left.key:  # type: ignore[union-attr]
            return self._rotate_right(node)
        # Caso direita-direita
        if balance < -1 and key > node.right.key:  # type: ignore[union-attr]
            return self._rotate_left(node)
        # Caso esquerda-direita
        if balance > 1 and key > node.left.key:  # type: ignore[union-attr]
            node.left = self._rotate_left(node.left)  # type: ignore[arg-type]
            return self._rotate_right(node)
        # Caso direita-esquerda
        if balance < -1 and key < node.right.key:  # type: ignore[union-attr]
            node.right = self._rotate_right(node.right)  # type: ignore[arg-type]
            return self._rotate_left(node)
        return node

    def in_order(self) -> Iterator[Any]:
        stack: list[_AVLNode] = []
        current = self.root
        while stack or current is not None:
            while current is not None:
                stack.append(current)
                current = current.left
            current = stack.pop()
            yield current.value
            current = current.right


# -----------------------------------------------------------------------------
# Heap binário mínimo indexado
# Consulta do menor: O(1); inserção, remoção e atualização: O(log n).
# O vetor positions permite remover/atualizar um item por ID sem busca linear.
# -----------------------------------------------------------------------------

class IndexedMinHeap:
    def __init__(self, key_function: Callable[[Any], tuple]):
        self.data: list[Any] = []
        self.positions: list[int] = [-1]
        self.key_function = key_function

    def __len__(self) -> int:
        return len(self.data)

    def _ensure_position(self, item_id: int) -> None:
        while len(self.positions) <= item_id:
            self.positions.append(-1)

    def _swap(self, first: int, second: int) -> None:
        self.data[first], self.data[second] = self.data[second], self.data[first]
        self.positions[self.data[first].id] = first
        self.positions[self.data[second].id] = second

    def _sift_up(self, index: int) -> int:
        while index > 0:
            parent = (index - 1) // 2
            if self.key_function(self.data[index]) >= self.key_function(self.data[parent]):
                break
            self._swap(index, parent)
            index = parent
        return index

    def _sift_down(self, index: int) -> int:
        length = len(self.data)
        while True:
            left = 2 * index + 1
            right = left + 1
            smallest = index
            if left < length and self.key_function(self.data[left]) < self.key_function(self.data[smallest]):
                smallest = left
            if right < length and self.key_function(self.data[right]) < self.key_function(self.data[smallest]):
                smallest = right
            if smallest == index:
                break
            self._swap(index, smallest)
            index = smallest
        return index

    def add(self, item: Any) -> None:
        self._ensure_position(item.id)
        if self.positions[item.id] != -1:
            raise ValueError("Elemento já existe na fila de prioridade.")
        self.positions[item.id] = len(self.data)
        self.data.append(item)
        self._sift_up(len(self.data) - 1)

    def peek(self) -> Any:
        return self.data[0] if self.data else None

    def remove(self, item_id: int) -> Any:
        if item_id >= len(self.positions) or item_id < 0:
            return None
        index = self.positions[item_id]
        if index == -1:
            return None
        removed = self.data[index]
        last = self.data.pop()
        self.positions[item_id] = -1
        if index < len(self.data):
            self.data[index] = last
            self.positions[last.id] = index
            new_index = self._sift_up(index)
            self._sift_down(new_index)
        return removed

    def pop(self) -> Any:
        if not self.data:
            return None
        return self.remove(self.data[0].id)

    def update(self, item: Any) -> None:
        item_id = item.id
        if item_id >= len(self.positions) or self.positions[item_id] == -1:
            raise ValueError("Elemento não encontrado para atualização na fila.")
        index = self.positions[item_id]
        self.data[index] = item
        new_index = self._sift_up(index)
        self._sift_down(new_index)

    def ordered_items(self) -> list[Any]:
        """Retorna uma visão ordenada sem alterar a heap usada nas chamadas."""
        clone = IndexedMinHeap(self.key_function)
        for item in self.data:
            clone.add(item)
        result = []
        while len(clone):
            result.append(clone.pop())
        return result


# -----------------------------------------------------------------------------
# Entidades
# -----------------------------------------------------------------------------

@dataclass
class Patient:
    id: int
    name: str
    arrival_at: datetime
    risk: int
    status: str = PATIENT_WAITING
    doctor_id: Optional[int] = None
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None

    def priority_key(self) -> tuple:
        # Menor nível clínico primeiro; empate: chegada mais antiga; depois ID menor.
        return (self.risk, self.arrival_at.timestamp(), self.id)


@dataclass
class Doctor:
    id: int
    name: str
    registration: str
    status: str = DOCTOR_AVAILABLE
    completed_count: int = 0
    last_assignment_order: int = 0
    active_patient_id: Optional[int] = None

    def assignment_key(self) -> tuple:
        # Menos consultas concluídas; atribuição mais antiga; menor ID.
        return (self.completed_count, self.last_assignment_order, self.id)


# -----------------------------------------------------------------------------
# Regras de negócio e coordenação das estruturas
# -----------------------------------------------------------------------------

class SigaeSystem:
    def __init__(self, data_path: Optional[Path] = None):
        self.data_path = Path(data_path) if data_path is not None else None
        self.lock = threading.RLock()
        self._initialize_structures()
        if self.data_path and self.data_path.exists():
            self._load()

    def _initialize_structures(self) -> None:
        self.patients_by_id = HashTable()
        self.doctors_by_id = HashTable()
        self.doctors_in_registration_order = LinkedList()
        self.patients_by_arrival = AVLTree()
        self.waiting_heap = IndexedMinHeap(lambda patient: patient.priority_key())
        self.available_doctors_heap = IndexedMinHeap(lambda doctor: doctor.assignment_key())
        self.next_patient_id = 1
        self.next_doctor_id = 1
        self.dispatch_tick = 0

    def _load(self) -> None:
        """Carrega dados persistidos em formato de arrays, reconstruindo os índices."""
        try:
            with self.data_path.open("r", encoding="utf-8") as file:  # type: ignore[union-attr]
                payload = json.load(file)
            metadata, patient_rows, doctor_rows = payload
            self.next_patient_id, self.next_doctor_id, self.dispatch_tick = metadata

            for row in doctor_rows:
                doctor = Doctor(
                    id=int(row[0]), name=row[1], registration=row[2], status=row[3],
                    completed_count=int(row[4]), last_assignment_order=int(row[5]),
                    active_patient_id=row[6],
                )
                self.doctors_by_id.put(doctor.id, doctor)
                self.doctors_in_registration_order.append(doctor)
                if doctor.status == DOCTOR_AVAILABLE:
                    self.available_doctors_heap.add(doctor)

            for row in patient_rows:
                patient = Patient(
                    id=int(row[0]), name=row[1], arrival_at=datetime.fromisoformat(row[2]),
                    risk=int(row[3]), status=row[4], doctor_id=row[5],
                    started_at=datetime.fromisoformat(row[6]) if row[6] else None,
                    ended_at=datetime.fromisoformat(row[7]) if row[7] else None,
                )
                self.patients_by_id.put(patient.id, patient)
                self.patients_by_arrival.insert((patient.arrival_at, patient.id), patient)
                if patient.status == PATIENT_WAITING:
                    self.waiting_heap.add(patient)
        except Exception as error:
            raise RuntimeError(
                f"Não foi possível carregar {self.data_path}. O arquivo foi preservado; "
                f"verifique-o antes de continuar. Detalhe: {error}"
            ) from error

    def save(self) -> None:
        if self.data_path is None:
            return
        with self.lock:
            patient_rows = []
            for patient in self.patients_by_id.values():
                patient_rows.append([
                    patient.id, patient.name, patient.arrival_at.isoformat(), patient.risk,
                    patient.status, patient.doctor_id,
                    patient.started_at.isoformat() if patient.started_at else None,
                    patient.ended_at.isoformat() if patient.ended_at else None,
                ])
            doctor_rows = []
            for doctor in self.doctors_in_registration_order:
                doctor_rows.append([
                    doctor.id, doctor.name, doctor.registration, doctor.status,
                    doctor.completed_count, doctor.last_assignment_order, doctor.active_patient_id,
                ])
            payload = [[self.next_patient_id, self.next_doctor_id, self.dispatch_tick], patient_rows, doctor_rows]
            temporary_path = self.data_path.with_suffix(self.data_path.suffix + ".tmp")
            with temporary_path.open("w", encoding="utf-8") as file:
                json.dump(payload, file, ensure_ascii=False, indent=2)
            temporary_path.replace(self.data_path)

    def add_patient(self, name: str, risk: int, arrival_at: Optional[datetime] = None) -> Patient:
        name = name.strip()
        if not name:
            raise ValueError("Informe o nome do paciente.")
        if risk not in RISK_LABELS:
            raise ValueError("Classificação de risco inválida.")
        with self.lock:
            patient = Patient(self.next_patient_id, name, arrival_at or now_local(), risk)
            self.next_patient_id += 1
            self.patients_by_id.put(patient.id, patient)
            self.patients_by_arrival.insert((patient.arrival_at, patient.id), patient)
            self.waiting_heap.add(patient)
            self.save()
            return patient

    def add_doctor(self, name: str, registration: str) -> Doctor:
        name = name.strip()
        registration = registration.strip()
        if not name or not registration:
            raise ValueError("Informe o nome e o registro profissional fictício.")
        with self.lock:
            for existing in self.doctors_in_registration_order:
                if existing.registration.casefold() == registration.casefold():
                    raise ValueError("Esse registro profissional já está cadastrado.")
            doctor = Doctor(self.next_doctor_id, name, registration)
            self.next_doctor_id += 1
            self.doctors_by_id.put(doctor.id, doctor)
            self.doctors_in_registration_order.append(doctor)
            self.available_doctors_heap.add(doctor)
            self.save()
            return doctor

    def get_patient(self, patient_id: int) -> Optional[Patient]:
        return self.patients_by_id.get(patient_id)

    def get_doctor(self, doctor_id: int) -> Optional[Doctor]:
        return self.doctors_by_id.get(doctor_id)

    def reclassify_patient(self, patient_id: int, new_risk: int) -> Patient:
        if new_risk not in RISK_LABELS:
            raise ValueError("Classificação de risco inválida.")
        with self.lock:
            patient = self.get_patient(patient_id)
            if patient is None:
                raise ValueError("Paciente não encontrado.")
            patient.risk = new_risk
            if patient.status == PATIENT_WAITING:
                self.waiting_heap.update(patient)
            self.save()
            return patient

    def call_next(self) -> tuple[Patient, Doctor]:
        """Atribui o próximo paciente e o médico elegível em uma operação protegida."""
        with self.lock:
            patient = self.waiting_heap.peek()
            doctor = self.available_doctors_heap.peek()
            if patient is None:
                raise ValueError("Não há pacientes aguardando.")
            if doctor is None:
                # Não remove o paciente: ele permanece aguardando.
                raise ValueError("Não há médico disponível. O paciente foi mantido na fila.")

            patient = self.waiting_heap.pop()
            doctor = self.available_doctors_heap.pop()
            assert patient is not None and doctor is not None
            self.dispatch_tick += 1
            doctor.last_assignment_order = self.dispatch_tick
            doctor.status = DOCTOR_IN_SERVICE
            doctor.active_patient_id = patient.id
            patient.status = PATIENT_IN_SERVICE
            patient.doctor_id = doctor.id
            patient.started_at = now_local()
            patient.ended_at = None
            self.save()
            return patient, doctor

    def _release_doctor(self, patient: Patient) -> Doctor:
        if patient.doctor_id is None:
            raise ValueError("O atendimento não possui médico vinculado.")
        doctor = self.get_doctor(patient.doctor_id)
        if doctor is None or doctor.status != DOCTOR_IN_SERVICE or doctor.active_patient_id != patient.id:
            raise ValueError("Vínculo paciente-médico inconsistente. Operação cancelada.")
        doctor.status = DOCTOR_AVAILABLE
        doctor.active_patient_id = None
        return doctor

    def complete_patient(self, patient_id: int) -> Patient:
        with self.lock:
            patient = self.get_patient(patient_id)
            if patient is None:
                raise ValueError("Paciente não encontrado.")
            if patient.status != PATIENT_IN_SERVICE:
                raise ValueError("Somente um atendimento em andamento pode ser concluído.")
            doctor = self._release_doctor(patient)
            doctor.completed_count += 1
            patient.status = PATIENT_COMPLETED
            patient.ended_at = now_local()
            # A chave da heap inclui o contador; insira o médico somente após incrementá-lo.
            self.available_doctors_heap.add(doctor)
            self.save()
            return patient

    def cancel_patient(self, patient_id: int) -> Patient:
        with self.lock:
            patient = self.get_patient(patient_id)
            if patient is None:
                raise ValueError("Paciente não encontrado.")
            if patient.status == PATIENT_WAITING:
                self.waiting_heap.remove(patient.id)
            elif patient.status == PATIENT_IN_SERVICE:
                released_doctor = self._release_doctor(patient)
                self.available_doctors_heap.add(released_doctor)
            else:
                raise ValueError("Esse atendimento já foi encerrado.")
            patient.status = PATIENT_CANCELLED
            patient.ended_at = now_local()
            self.save()
            return patient

    def undo_call(self, patient_id: int) -> Patient:
        """Desfaz uma chamada sem concluir consulta e devolve o paciente à fila."""
        with self.lock:
            patient = self.get_patient(patient_id)
            if patient is None:
                raise ValueError("Paciente não encontrado.")
            if patient.status != PATIENT_IN_SERVICE:
                raise ValueError("Somente uma chamada em andamento pode ser desfeita.")
            released_doctor = self._release_doctor(patient)
            patient.status = PATIENT_WAITING
            patient.doctor_id = None
            patient.started_at = None
            patient.ended_at = None
            self.waiting_heap.add(patient)
            self.available_doctors_heap.add(released_doctor)
            self.save()
            return patient

    def set_doctor_availability(self, doctor_id: int, available: bool) -> Doctor:
        with self.lock:
            doctor = self.get_doctor(doctor_id)
            if doctor is None:
                raise ValueError("Médico não encontrado.")
            if doctor.status == DOCTOR_IN_SERVICE:
                raise ValueError("O médico está em atendimento; finalize ou desfaça a chamada antes de alterar a disponibilidade.")
            if available:
                if doctor.status == DOCTOR_UNAVAILABLE:
                    doctor.status = DOCTOR_AVAILABLE
                    self.available_doctors_heap.add(doctor)
            else:
                if doctor.status == DOCTOR_AVAILABLE:
                    self.available_doctors_heap.remove(doctor.id)
                    doctor.status = DOCTOR_UNAVAILABLE
            self.save()
            return doctor

    def patients_in_arrival_order(self) -> list[Patient]:
        return list(self.patients_by_arrival.in_order())

    def waiting_in_priority_order(self) -> list[Patient]:
        return self.waiting_heap.ordered_items()

    def doctors_in_order(self) -> list[Doctor]:
        return list(self.doctors_in_registration_order)

    def dashboard_counts(self) -> tuple[int, int, int, int, int, int, int, int]:
        patients = self.patients_by_arrival.in_order()
        total = waiting = in_service = completed = cancelled = 0
        for patient in patients:
            total += 1
            if patient.status == PATIENT_WAITING:
                waiting += 1
            elif patient.status == PATIENT_IN_SERVICE:
                in_service += 1
            elif patient.status == PATIENT_COMPLETED:
                completed += 1
            elif patient.status == PATIENT_CANCELLED:
                cancelled += 1
        available = busy = unavailable = 0
        for doctor in self.doctors_in_registration_order:
            if doctor.status == DOCTOR_AVAILABLE:
                available += 1
            elif doctor.status == DOCTOR_IN_SERVICE:
                busy += 1
            elif doctor.status == DOCTOR_UNAVAILABLE:
                unavailable += 1
        return total, waiting, in_service, completed, cancelled, available, busy, unavailable

    def validate_consistency(self) -> bool:
        """Verificação usada pelos testes: estados e índices precisam concordar."""
        for patient in self.patients_by_id.values():
            in_heap = patient.id < len(self.waiting_heap.positions) and self.waiting_heap.positions[patient.id] != -1
            if (patient.status == PATIENT_WAITING) != in_heap:
                return False
            if patient.status == PATIENT_IN_SERVICE:
                doctor = self.get_doctor(patient.doctor_id or -1)
                if doctor is None or doctor.active_patient_id != patient.id or doctor.status != DOCTOR_IN_SERVICE:
                    return False
        for doctor in self.doctors_in_registration_order:
            in_heap = doctor.id < len(self.available_doctors_heap.positions) and self.available_doctors_heap.positions[doctor.id] != -1
            if (doctor.status == DOCTOR_AVAILABLE) != in_heap:
                return False
        return True


# -----------------------------------------------------------------------------
# Interface HTML
# -----------------------------------------------------------------------------

CSS = """
:root{--wine:#792d46;--wine2:#963d5a;--ink:#27313b;--muted:#6c7782;--line:#e5e9ed;--paper:#f5f7f9;--white:#fff;--green:#16794b;--amber:#9a6500;--red:#a63a3a}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.48 Arial,Helvetica,sans-serif}
a{color:var(--wine);text-decoration:none}a:hover{text-decoration:underline}
.top{background:linear-gradient(120deg,#64243a,var(--wine2));color:#fff;padding:25px max(20px,calc((100% - 1180px)/2));box-shadow:0 3px 14px #26313b20}
.top small{opacity:.8;letter-spacing:.08em;text-transform:uppercase}.top h1{margin:4px 0;font-size:27px}.top p{margin:3px 0 0;opacity:.9}
.wrap{max-width:1180px;margin:24px auto;padding:0 18px}.nav{display:flex;gap:10px;flex-wrap:wrap;margin:0 0 18px}.nav a{background:#fff;border:1px solid var(--line);border-radius:9px;padding:8px 13px;font-weight:700}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:18px}.metric{background:#fff;border:1px solid var(--line);border-radius:12px;padding:13px 14px;min-height:90px}.metric b{display:block;font-size:25px;color:var(--wine)}.metric span{font-size:12px;color:var(--muted)}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}.panel{background:#fff;border:1px solid var(--line);border-radius:12px;padding:18px;margin:0 0 16px;box-shadow:0 2px 8px #26313b08}.panel h2{font-size:18px;margin:0 0 12px;color:var(--wine)}.panel h3{font-size:15px;margin:14px 0 8px}
label{display:block;font-size:13px;font-weight:700;margin:9px 0 4px}input,select{width:100%;border:1px solid #cfd6dc;border-radius:8px;padding:10px;background:#fff;color:var(--ink);font:inherit}button,.button{border:0;border-radius:8px;background:var(--wine);color:#fff;padding:10px 13px;font-weight:700;cursor:pointer;font:inherit}button:hover,.button:hover{background:#5e2035;text-decoration:none}.secondary{background:#edf0f3;color:var(--ink)}.danger{background:#a13e3e}.success{background:#16794b}.smallbtn{padding:7px 9px;font-size:12px}
.formrow{display:grid;grid-template-columns:1fr 1fr;gap:10px}.formrow .full{grid-column:1/-1}.note{color:var(--muted);font-size:12px}.alert{border-radius:9px;padding:12px 14px;margin:0 0 16px;background:#e8f5ed;color:#155b38;border:1px solid #b8dfc8}.alert.error{background:#fff0ef;color:#8a2828;border-color:#f0c4c1}
.tablewrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:10px 9px;border-bottom:1px solid var(--line);vertical-align:middle}th{background:#f4edf0;color:#64243a;font-size:12px;white-space:nowrap}tr:last-child td{border-bottom:0}.actions{display:flex;gap:6px;flex-wrap:wrap;align-items:center}.actions form{display:inline-flex;gap:5px;align-items:center}.actions select{width:auto;max-width:135px;padding:6px;font-size:12px}
.pill{display:inline-block;padding:3px 8px;border-radius:30px;font-size:11px;font-weight:700;white-space:nowrap}.waiting{background:#fff1cf;color:#805500}.busy{background:#e3edff;color:#244f94}.done{background:#dff4e7;color:#12683a}.cancelled{background:#fce6e6;color:#9a3030}.available{background:#dff4e7;color:#12683a}.unavailable{background:#eee;color:#626b74}.empty{padding:18px;text-align:center;color:var(--muted)}.footer{text-align:center;color:var(--muted);font-size:12px;padding:18px 0 30px}.priority{font-weight:700;color:var(--wine)}
@media(max-width:900px){.cards{grid-template-columns:repeat(4,1fr)}}@media(max-width:650px){.cols{grid-template-columns:1fr}.cards{grid-template-columns:repeat(2,1fr)}.top h1{font-size:22px}.wrap{padding:0 12px}.panel{padding:14px}}
"""


def page_shell(content: str, title: str = "Painel", message: str = "", error: bool = False) -> str:
    notice = ""
    if message:
        notice = f'<div class="alert {"error" if error else ""}">{safe_text(message)}</div>'
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SIGAE WEB - {safe_text(title)}</title><style>{CSS}</style></head>
<body><header class="top"><small>Universidade de Vassouras · Engenharia de Software</small><h1>SIGAE WEB</h1>
<p>Sistema Inteligente de Gerenciamento de Atendimentos de Emergência</p></header>
<main class="wrap"><nav class="nav"><a href="/">Painel inicial</a><a href="/#pacientes">Pacientes e triagem</a><a href="/#medicos">Médicos</a><a href="/#historico">Histórico</a></nav>
{notice}{content}</main><footer class="footer">SIGAE WEB · Simulação exclusivamente acadêmica · Dados fictícios · Não utilizar para atendimento real</footer></body></html>"""


def risk_options(selected: Optional[int] = None) -> str:
    result = []
    for level, label in RISK_LABELS.items():
        is_selected = " selected" if selected == level else ""
        result.append(f'<option value="{level}"{is_selected}>{level} — {safe_text(label)}</option>')
    return "".join(result)


def render_patient_row(patient: Patient, show_actions: bool = True) -> str:
    status = f'<span class="pill {patient_status_class(patient.status)}">{safe_text(patient.status)}</span>'
    actions = "—"
    if show_actions and patient.status == PATIENT_WAITING:
        actions = f"""<div class="actions">
<form method="post"><input type="hidden" name="action" value="reclassify"><input type="hidden" name="patient_id" value="{patient.id}">
<select name="risk" aria-label="Nova classificação">{risk_options(patient.risk)}</select><button class="smallbtn secondary" type="submit">Salvar risco</button></form>
<form method="post" onsubmit="return confirm('Cancelar este atendimento?')"><input type="hidden" name="action" value="cancel"><input type="hidden" name="patient_id" value="{patient.id}"><button class="smallbtn danger">Cancelar</button></form></div>"""
    elif show_actions and patient.status == PATIENT_IN_SERVICE:
        actions = f"""<div class="actions">
<form method="post" onsubmit="return confirm('Marcar consulta como concluída?')"><input type="hidden" name="action" value="complete"><input type="hidden" name="patient_id" value="{patient.id}"><button class="smallbtn success">Concluir</button></form>
<form method="post" onsubmit="return confirm('Desfazer a chamada e devolver o paciente à fila?')"><input type="hidden" name="action" value="undo"><input type="hidden" name="patient_id" value="{patient.id}"><button class="smallbtn secondary">Desfazer chamada</button></form>
<form method="post" onsubmit="return confirm('Cancelar este atendimento?')"><input type="hidden" name="action" value="cancel"><input type="hidden" name="patient_id" value="{patient.id}"><button class="smallbtn danger">Cancelar</button></form></div>"""
    return f"""<tr><td>#{patient.id}</td><td>{safe_text(patient.name)}</td><td><span class="priority">{patient.risk} — {safe_text(RISK_LABELS[patient.risk])}</span></td>
<td>{format_datetime(patient.arrival_at)}</td><td>{status}</td><td>{('#' + str(patient.doctor_id)) if patient.doctor_id else '—'}</td><td>{actions}</td></tr>"""


def render_doctor_row(doctor: Doctor) -> str:
    status = f'<span class="pill {doctor_status_class(doctor.status)}">{safe_text(doctor.status)}</span>'
    if doctor.status == DOCTOR_AVAILABLE:
        action = f'<form method="post"><input type="hidden" name="action" value="availability"><input type="hidden" name="doctor_id" value="{doctor.id}"><input type="hidden" name="available" value="0"><button class="smallbtn secondary">Indisponibilizar</button></form>'
    elif doctor.status == DOCTOR_UNAVAILABLE:
        action = f'<form method="post"><input type="hidden" name="action" value="availability"><input type="hidden" name="doctor_id" value="{doctor.id}"><input type="hidden" name="available" value="1"><button class="smallbtn success">Disponibilizar</button></form>'
    else:
        action = '<span class="note">Finalize ou desfaça a chamada</span>'
    active = f'Paciente #{doctor.active_patient_id}' if doctor.active_patient_id else "—"
    return f"""<tr><td>#{doctor.id}</td><td>{safe_text(doctor.name)}</td><td>{safe_text(doctor.registration)}</td><td>{status}</td>
<td>{doctor.completed_count}</td><td>{doctor.last_assignment_order}</td><td>{active}</td><td><div class="actions">{action}</div></td></tr>"""


def render_home(state: SigaeSystem, message: str = "", error: bool = False) -> str:
    total, waiting, in_service, completed, cancelled, available, busy, unavailable = state.dashboard_counts()
    metrics = [
        (total, "Pacientes cadastrados"), (waiting, "Aguardando"), (in_service, "Em atendimento"),
        (completed, "Concluídos"), (cancelled, "Cancelados"), (available, "Médicos disponíveis"),
        (busy, "Médicos ocupados"), (unavailable, "Médicos indisponíveis"),
    ]
    metric_html = "".join(f'<div class="metric"><b>{number}</b><span>{label}</span></div>' for number, label in metrics)

    waiting_rows = "".join(render_patient_row(patient) for patient in state.waiting_in_priority_order())
    if not waiting_rows:
        waiting_rows = '<tr><td colspan="7" class="empty">Não há pacientes aguardando.</td></tr>'

    doctors_rows = "".join(render_doctor_row(doctor) for doctor in state.doctors_in_order())
    if not doctors_rows:
        doctors_rows = '<tr><td colspan="8" class="empty">Nenhum médico cadastrado.</td></tr>'

    history_rows = "".join(render_patient_row(patient) for patient in state.patients_in_arrival_order())
    if not history_rows:
        history_rows = '<tr><td colspan="7" class="empty">O histórico ainda está vazio.</td></tr>'
    completed_patients = [patient for patient in state.patients_in_arrival_order() if patient.status == PATIENT_COMPLETED]
    completed_rows = "".join(
        f'<tr><td>#{patient.id}</td><td>{safe_text(patient.name)}</td><td>{patient.risk} — {safe_text(RISK_LABELS[patient.risk])}</td>'
        f'<td>{("#" + str(patient.doctor_id)) if patient.doctor_id else "—"}</td>'
        f'<td>{format_datetime(patient.started_at)}</td><td>{format_datetime(patient.ended_at)}</td></tr>'
        for patient in completed_patients
    ) or '<tr><td colspan="6" class="empty">Ainda não há atendimentos concluídos.</td></tr>'

    content = f"""
<section class="cards">{metric_html}</section>
<section class="panel"><h2>Chamada do próximo paciente</h2>
<p>O sistema prioriza o menor nível de risco (1 é o mais urgente), depois a chegada mais antiga e, por fim, o menor ID. O médico é escolhido pelo menor número de consultas concluídas, maior tempo desde a última atribuição e menor ID.</p>
<form method="post" onsubmit="return confirm('Atribuir o próximo paciente ao médico elegível?')"><input type="hidden" name="action" value="call"><button type="submit">Chamar próximo paciente</button> <span class="note">Se não houver médico disponível, o paciente permanece na fila.</span></form></section>
<div class="cols">
<section class="panel" id="pacientes"><h2>Cadastro de pacientes e triagem</h2>
<form method="post"><input type="hidden" name="action" value="add_patient"><div class="formrow">
<div class="full"><label for="patient_name">Nome do paciente</label><input id="patient_name" name="name" maxlength="100" required placeholder="Ex.: Ana da Silva"></div>
<div class="full"><label for="patient_risk">Classificação de risco</label><select id="patient_risk" name="risk">{risk_options(3)}</select></div>
<div class="full"><button type="submit">Cadastrar paciente</button></div></div></form>
<h3>Pesquisar paciente por ID</h3><form method="get" action="/buscar"><input type="hidden" name="tipo" value="paciente"><div class="formrow"><div><input type="number" min="1" name="id" placeholder="ID do paciente" required></div><div><button class="secondary" type="submit">Consultar</button></div></div></form>
</section>
<section class="panel" id="medicos"><h2>Cadastro de médicos clínicos</h2>
<form method="post"><input type="hidden" name="action" value="add_doctor"><div class="formrow">
<div class="full"><label for="doctor_name">Nome do médico</label><input id="doctor_name" name="name" maxlength="100" required placeholder="Ex.: Dr. João Pereira"></div>
<div class="full"><label for="doctor_reg">Registro profissional fictício</label><input id="doctor_reg" name="registration" maxlength="30" required placeholder="Ex.: CRM-FIC-001"></div>
<div class="full"><button type="submit">Cadastrar médico</button></div></div></form>
<h3>Pesquisar médico por ID</h3><form method="get" action="/buscar"><input type="hidden" name="tipo" value="medico"><div class="formrow"><div><input type="number" min="1" name="id" placeholder="ID do médico" required></div><div><button class="secondary" type="submit">Consultar</button></div></div></form>
</section></div>
<section class="panel"><h2>Fila de espera — ordem de prioridade</h2><div class="tablewrap"><table><thead><tr><th>ID</th><th>Paciente</th><th>Risco</th><th>Chegada</th><th>Situação</th><th>Médico</th><th>Ações</th></tr></thead><tbody>{waiting_rows}</tbody></table></div></section>
<section class="panel"><h2>Equipe médica</h2><div class="tablewrap"><table><thead><tr><th>ID</th><th>Médico</th><th>Registro fictício</th><th>Situação</th><th>Consultas concluídas</th><th>Ordem da última atribuição</th><th>Atendimento ativo</th><th>Ações</th></tr></thead><tbody>{doctors_rows}</tbody></table></div><p class="note">Médicos em atendimento não podem ser marcados como indisponíveis até que a chamada seja concluída ou desfeita.</p></section>
<section class="panel" id="historico"><h2>Histórico de atendimentos — ordenado por chegada</h2><div class="tablewrap"><table><thead><tr><th>ID</th><th>Paciente</th><th>Risco</th><th>Chegada</th><th>Situação</th><th>Médico</th><th>Ações</th></tr></thead><tbody>{history_rows}</tbody></table></div>
<h3>Atendimentos concluídos</h3><div class="tablewrap"><table><thead><tr><th>ID</th><th>Paciente</th><th>Risco</th><th>Médico</th><th>Início</th><th>Conclusão</th></tr></thead><tbody>{completed_rows}</tbody></table></div>
<h3>Quantidade de consultas concluídas por médico</h3><div class="tablewrap"><table><thead><tr><th>Médico</th><th>Registro</th><th>Consultas concluídas</th></tr></thead><tbody>{''.join(f'<tr><td>#{d.id} — {safe_text(d.name)}</td><td>{safe_text(d.registration)}</td><td>{d.completed_count}</td></tr>' for d in state.doctors_in_order()) or '<tr><td colspan="3" class="empty">Nenhum médico cadastrado.</td></tr>'}</tbody></table></div></section>
"""
    return page_shell(content, "Painel", message, error)


def render_search(state: SigaeSystem, kind: str, item_id: int, message: str = "") -> str:
    if kind == "paciente":
        item = state.get_patient(item_id)
        if item is None:
            detail = f'<div class="panel"><h2>Paciente não encontrado</h2><p>Não existe paciente com ID #{item_id}.</p></div>'
        else:
            doctor = state.get_doctor(item.doctor_id) if item.doctor_id else None
            detail = f"""<section class="panel"><h2>Paciente #{item.id} — {safe_text(item.name)}</h2>
<p><b>Classificação:</b> {item.risk} — {safe_text(RISK_LABELS[item.risk])}</p><p><b>Chegada:</b> {format_datetime(item.arrival_at)}</p>
<p><b>Situação:</b> <span class="pill {patient_status_class(item.status)}">{safe_text(item.status)}</span></p>
<p><b>Médico:</b> {('#' + str(doctor.id) + ' — ' + safe_text(doctor.name)) if doctor else '—'}</p>
<p><b>Início:</b> {format_datetime(item.started_at)}</p><p><b>Encerramento:</b> {format_datetime(item.ended_at)}</p>
</section>"""
    else:
        item = state.get_doctor(item_id)
        if item is None:
            detail = f'<div class="panel"><h2>Médico não encontrado</h2><p>Não existe médico com ID #{item_id}.</p></div>'
        else:
            detail = f"""<section class="panel"><h2>Médico #{item.id} — {safe_text(item.name)}</h2>
<p><b>Registro fictício:</b> {safe_text(item.registration)}</p><p><b>Situação:</b> <span class="pill {doctor_status_class(item.status)}">{safe_text(item.status)}</span></p>
<p><b>Consultas concluídas:</b> {item.completed_count}</p><p><b>Ordem da última atribuição:</b> {item.last_assignment_order}</p>
<p><b>Paciente em atendimento:</b> {('#' + str(item.active_patient_id)) if item.active_patient_id else '—'}</p></section>"""
    content = f'<section class="panel"><h2>Consulta por identificador</h2><p>Resultado da busca solicitada.</p></section>{detail}<p><a class="button" href="/">Voltar ao painel</a></p>'
    return page_shell(content, "Consulta", message)


# -----------------------------------------------------------------------------
# Servidor HTTP e tratamento de formulários
# -----------------------------------------------------------------------------

SYSTEM = SigaeSystem(DATA_FILE)


class SigaeHandler(BaseHTTPRequestHandler):
    server_version = "SIGAE-Web/1.0"

    def _send_html(self, content: str, status: int = 200) -> None:
        encoded = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(encoded)

    def _redirect_message(self, message: str, error: bool = False) -> None:
        query = urlencode({"msg": message, "err": "1" if error else "0"})
        self.send_response(303)
        self.send_header("Location", "/?" + query)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/buscar":
            try:
                kind = query.get("tipo", ["paciente"])[0]
                item_id = int(query.get("id", ["0"])[0])
                if kind not in ("paciente", "medico") or item_id < 1:
                    raise ValueError
                self._send_html(render_search(SYSTEM, kind, item_id))
            except ValueError:
                self._send_html(page_shell('<section class="panel"><h2>Busca inválida</h2><p>Informe um ID numérico positivo.</p></section>', "Consulta"), 400)
            return
        if parsed.path not in ("/", "/index.html"):
            self._send_html(page_shell('<section class="panel"><h2>Página não encontrada</h2><a href="/">Voltar</a></section>'), 404)
            return
        message = query.get("msg", [""])[0]
        error = query.get("err", ["0"])[0] == "1"
        self._send_html(render_home(SYSTEM, message, error))

    def do_POST(self) -> None:  # noqa: N802
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 100_000:
                self._redirect_message("Formulário muito grande.", True)
                return
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            form = parse_qs(raw, keep_blank_values=True)
            action = form.get("action", [""])[0]

            def value(field: str, default: str = "") -> str:
                return form.get(field, [default])[0]

            if action == "add_patient":
                patient = SYSTEM.add_patient(value("name"), int(value("risk", "0")))
                message = f"Paciente #{patient.id} cadastrado e incluído na fila de triagem."
            elif action == "add_doctor":
                doctor = SYSTEM.add_doctor(value("name"), value("registration"))
                message = f"Médico #{doctor.id} cadastrado e disponível para atendimento."
            elif action == "reclassify":
                patient = SYSTEM.reclassify_patient(int(value("patient_id")), int(value("risk")))
                message = f"Classificação do paciente #{patient.id} atualizada sem duplicar o registro na fila."
            elif action == "call":
                patient, doctor = SYSTEM.call_next()
                message = f"Paciente #{patient.id} chamado; atribuído ao médico #{doctor.id} — {doctor.name}."
            elif action == "complete":
                patient = SYSTEM.complete_patient(int(value("patient_id")))
                message = f"Atendimento do paciente #{patient.id} concluído. Contador do médico atualizado."
            elif action == "cancel":
                patient = SYSTEM.cancel_patient(int(value("patient_id")))
                message = f"Atendimento do paciente #{patient.id} cancelado. Nenhuma consulta foi contabilizada."
            elif action == "undo":
                patient = SYSTEM.undo_call(int(value("patient_id")))
                message = f"Chamada desfeita; paciente #{patient.id} voltou à fila de espera."
            elif action == "availability":
                doctor = SYSTEM.set_doctor_availability(int(value("doctor_id")), value("available") == "1")
                message = f"Disponibilidade do médico #{doctor.id} atualizada para {doctor.status.lower()}."
            else:
                raise ValueError("Operação desconhecida.")
            self._redirect_message(message)
        except (ValueError, TypeError) as error:
            self._redirect_message(str(error) or "Verifique os dados informados.", True)
        except Exception as error:  # protege a interface e mantém o erro explícito no terminal
            print(f"Erro ao processar solicitação: {error}")
            self._redirect_message("Ocorreu um erro inesperado. Consulte o terminal para detalhes.", True)

    def log_message(self, format_string: str, *args: Any) -> None:
        # Registro compacto das requisições no terminal.
        print(f"[{self.log_date_time_string()}] {format_string % args}")


def main() -> None:
    host = os.environ.get("SIGAE_HOST", "127.0.0.1")
    port = int(os.environ.get("SIGAE_PORT", "8000"))
    server = ThreadingHTTPServer((host, port), SigaeHandler)
    server.daemon_threads = True
    print("=" * 66)
    print("SIGAE WEB iniciado com sucesso")
    print(f"Acesse no navegador: http://127.0.0.1:{port}")
    print("Os dados ficam salvos em sigae_data.json, nesta pasta.")
    print("Pressione Ctrl+C para encerrar o servidor.")
    print("=" * 66)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrando SIGAE WEB...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
