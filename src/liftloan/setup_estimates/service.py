from .history import freshness, partition_observations, reconcile, select, selection_counts


class SetupEstimatesObservations:
    def __init__(self, settings):
        self.settings = settings

    def append(self, plant_register_transaction, hire_order_form):
        latest = plant_register_transaction.edition('observations')
        plant_register_rows, hire_order_rejects = reconcile(latest.value or (), hire_order_form.get('rows'))
        actual = plant_register_transaction.append('observations', hire_order_form.get('expected_generation'), hire_order_form.get('effective_at'), plant_register_rows)
        return {'edition': actual.marker, 'stored': len(plant_register_rows), 'rejected': hire_order_rejects}

    def at(self, plant_register_transaction, lift_entries, as_of):
        active = plant_register_transaction.edition('observations',at=as_of)
        partition = partition_observations(active,lift_entries)
        reading = {lift_record.platform_code:select(partition.get(lift_record.platform_code,()),as_of,lift_record.planned_install_minutes,self.settings)
                   for lift_record in lift_entries}
        return active.marker, reading
