# -*- coding: utf-8 -*-
"""Testes automatizados das regras e estruturas do SIGAE WEB.
Executar: python -m unittest -v test_sigae.py
"""

import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from app import (
    SigaeSystem, PATIENT_WAITING, PATIENT_IN_SERVICE, PATIENT_COMPLETED,
    PATIENT_CANCELLED, DOCTOR_AVAILABLE, DOCTOR_UNAVAILABLE,
)


class SigaeTests(unittest.TestCase):
    def setUp(self):
        self.system = SigaeSystem()
        self.base = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)

    def test_priority_uses_risk_then_arrival_then_id(self):
        # Cadastro fora da ordem cronológica e com níveis de risco repetidos.
        later_emergency = self.system.add_patient("Paciente A", 1, self.base + timedelta(minutes=20))
        urgent = self.system.add_patient("Paciente B", 3, self.base)
        earlier_emergency = self.system.add_patient("Paciente C", 1, self.base + timedelta(minutes=5))
        same_time_emergency = self.system.add_patient("Paciente D", 1, self.base + timedelta(minutes=5))

        ordered = self.system.waiting_in_priority_order()
        expected = [earlier_emergency.id, same_time_emergency.id, later_emergency.id, urgent.id]
        self.assertEqual([p.id for p in ordered], expected)
        # A sequência real de chamadas usa a mesma heap de prioridade.
        for index in range(4):
            self.system.add_doctor(f"Médico {index}", f"CRM-FIC-ORDER-{index}")
        called_ids = [self.system.call_next()[0].id for _ in range(4)]
        self.assertEqual(called_ids, expected)
        self.assertTrue(self.system.validate_consistency())

    def test_reclassification_updates_heap_without_duplicate(self):
        first = self.system.add_patient("Maria", 5, self.base)
        second = self.system.add_patient("Pedro", 3, self.base + timedelta(minutes=1))
        self.system.reclassify_patient(first.id, 1)
        self.assertEqual([p.id for p in self.system.waiting_in_priority_order()], [first.id, second.id])
        self.assertEqual(self.system.waiting_heap.positions.count(self.system.waiting_heap.positions[first.id]), 1)
        self.assertEqual(self.system.patients_by_id.size, 2)
        self.assertTrue(self.system.validate_consistency())

    def test_doctor_tie_break_and_load_balancing(self):
        d1 = self.system.add_doctor("Doutor 1", "CRM-FIC-1")
        d2 = self.system.add_doctor("Doutor 2", "CRM-FIC-2")
        d3 = self.system.add_doctor("Doutor 3", "CRM-FIC-3")
        p1 = self.system.add_patient("P1", 1, self.base)
        p2 = self.system.add_patient("P2", 2, self.base + timedelta(minutes=1))
        p3 = self.system.add_patient("P3", 3, self.base + timedelta(minutes=2))

        _, selected1 = self.system.call_next()
        _, selected2 = self.system.call_next()
        _, selected3 = self.system.call_next()
        self.assertEqual([selected1.id, selected2.id, selected3.id], [d1.id, d2.id, d3.id])

        # d1 conclui; d2 e d3 têm a chamada desfeita e continuam com contador zero.
        self.system.complete_patient(p1.id)
        self.system.undo_call(p2.id)
        self.system.undo_call(p3.id)
        _, selected4 = self.system.call_next()
        self.assertIn(selected4.id, (d2.id, d3.id))
        self.assertEqual(selected4.completed_count, 0)
        self.assertTrue(self.system.validate_consistency())

    def test_no_available_doctor_does_not_remove_patient_from_queue(self):
        doctor = self.system.add_doctor("Doutora", "CRM-FIC-10")
        patient = self.system.add_patient("Paciente", 1, self.base)
        self.system.set_doctor_availability(doctor.id, False)
        with self.assertRaisesRegex(ValueError, "mantido na fila"):
            self.system.call_next()
        self.assertEqual(patient.status, PATIENT_WAITING)
        self.assertEqual(len(self.system.waiting_heap), 1)
        self.assertEqual(self.system.get_doctor(doctor.id).status, DOCTOR_UNAVAILABLE)
        self.assertTrue(self.system.validate_consistency())

    def test_complete_cancel_and_undo_have_correct_counters(self):
        doctor = self.system.add_doctor("Doutor", "CRM-FIC-20")
        p1 = self.system.add_patient("Concluir", 1, self.base)
        self.system.call_next()
        self.system.complete_patient(p1.id)
        self.assertEqual(self.system.get_doctor(doctor.id).completed_count, 1)
        self.assertEqual(p1.status, PATIENT_COMPLETED)

        p2 = self.system.add_patient("Desfazer", 2, self.base + timedelta(minutes=1))
        self.system.call_next()
        self.system.undo_call(p2.id)
        self.assertEqual(p2.status, PATIENT_WAITING)
        self.assertEqual(self.system.get_doctor(doctor.id).completed_count, 1)

        p3 = self.system.add_patient("Cancelar", 3, self.base + timedelta(minutes=2))
        self.system.cancel_patient(p3.id)
        self.assertEqual(p3.status, PATIENT_CANCELLED)
        self.assertEqual(self.system.get_doctor(doctor.id).completed_count, 1)
        self.assertTrue(self.system.validate_consistency())

    def test_busy_doctor_cannot_become_unavailable(self):
        doctor = self.system.add_doctor("Doutor", "CRM-FIC-30")
        patient = self.system.add_patient("Paciente", 1, self.base)
        self.system.call_next()
        with self.assertRaisesRegex(ValueError, "está em atendimento"):
            self.system.set_doctor_availability(doctor.id, False)
        self.system.cancel_patient(patient.id)
        self.assertEqual(self.system.get_doctor(doctor.id).status, DOCTOR_AVAILABLE)

    def test_search_and_arrival_history(self):
        late = self.system.add_patient("Chegou depois", 2, self.base + timedelta(hours=2))
        early = self.system.add_patient("Chegou antes", 4, self.base)
        doctor = self.system.add_doctor("Doutor", "CRM-FIC-40")
        self.assertIs(self.system.get_patient(late.id), late)
        self.assertIs(self.system.get_doctor(doctor.id), doctor)
        self.assertEqual([p.id for p in self.system.patients_in_arrival_order()], [early.id, late.id])


    def test_simultaneous_calls_do_not_assign_same_doctor_twice(self):
        doctors = [self.system.add_doctor(f"Doutor {i}", f"CRM-FIC-S{i}") for i in range(4)]
        patients = [self.system.add_patient(f"Paciente {i}", (i % 5) + 1, self.base + timedelta(minutes=i)) for i in range(4)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _index: self.system.call_next(), range(4)))
        assigned_doctors = [doctor.id for _patient, doctor in results]
        assigned_patients = [patient.id for patient, _doctor in results]
        self.assertEqual(len(set(assigned_doctors)), 4)
        self.assertEqual(len(set(assigned_patients)), 4)
        self.assertEqual({doctor.status for doctor in doctors}, {"Em atendimento"})
        self.assertTrue(self.system.validate_consistency())

    def test_hash_resize_and_avl_adversarial_arrival_order(self):
        patients = []
        # Entrada em ordem decrescente para forçar rotações na AVL e redimensionamento da hash.
        for index in range(75, 0, -1):
            patients.append(self.system.add_patient(f"Paciente {index}", 3, self.base + timedelta(minutes=index)))
        self.assertEqual(self.system.patients_by_id.size, 75)
        self.assertGreater(self.system.patients_by_id.capacity, 17)
        ordered = self.system.patients_in_arrival_order()
        self.assertEqual([p.arrival_at for p in ordered], sorted(p.arrival_at for p in patients))
        for patient in patients:
            self.assertIs(self.system.get_patient(patient.id), patient)
        self.assertTrue(self.system.validate_consistency())

    def test_persistence_rebuilds_custom_indexes(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dados.json"
            original = SigaeSystem(path)
            doctor = original.add_doctor("Persistente", "CRM-FIC-50")
            patient = original.add_patient("Paciente Persistente", 2, self.base)
            original.call_next()

            restored = SigaeSystem(path)
            self.assertEqual(restored.get_patient(patient.id).status, PATIENT_IN_SERVICE)
            self.assertEqual(restored.get_doctor(doctor.id).active_patient_id, patient.id)
            self.assertTrue(restored.validate_consistency())


if __name__ == "__main__":
    unittest.main(verbosity=2)
