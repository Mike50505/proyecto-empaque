"""Review and delete programs that have no operational history."""
import hashlib
import json
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from .models import Program, Capture, OpeningBalance, Allocation, Revision, ClosedPeriod, WeekTransfer
from .services import require, lock_ledger, audit, check_open


def review(program):
    orders=list(program.lines.filter(archived=False).order_by('id').values('id','reference','part__number','quantity'))
    info={'id':program.pk,'client':program.client,'scope':program.scope,'year':program.year,'week':program.week,'reference':program.reference,'published':program.published,'version':program.version}
    reasons=[]
    if Capture.objects.filter(target__program=program).exists():
        reasons.append('El programa tiene capturas registradas, incluidas las anuladas. Conserva su historial; puedes ocultarlo de piso.')
    if OpeningBalance.objects.filter(demand__program=program).exists():
        reasons.append('El programa tiene saldos iniciales registrados.')
    if Allocation.objects.filter(demand__program=program).exists():
        reasons.append('El programa tiene asignaciones de producción o excedentes.')
    if Revision.objects.filter(demand__program=program).exists():
        reasons.append('El programa tiene revisiones de demanda registradas.')
    if WeekTransfer.objects.filter(demand__program=program).exists() or program.lines.filter(carry_to__isnull=False).exists():
        reasons.append('El programa tiene traslados semanales registrados. Conserva su historial.')
    if ClosedPeriod.objects.filter(date=timezone.localdate()).exists():
        reasons.append('La fecha operativa actual está cerrada.')
    signature=hashlib.sha256(json.dumps({'program':info,'orders':orders},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'program':info,'orders':orders,'order_count':len(orders),'quantity':sum(row['quantity'] for row in orders),'can_delete':not reasons,'blocked_reasons':reasons,'confirmation':signature}


@transaction.atomic
def restore_archived(actor, pk, reason):
    require(actor,'plan');lock_ledger();check_open(timezone.localdate())
    if not isinstance(reason,str) or not reason.strip():
        raise ValidationError('Indica el motivo para restaurar las órdenes.')
    program=Program.objects.select_for_update().get(pk=pk)
    orders=list(program.lines.select_for_update().filter(archived=True).select_related('part').order_by('id'))
    if not orders:
        raise ValidationError('El programa no tiene órdenes retiradas para restaurar.')
    conflicts=[line.part.number for line in orders if program.lines.filter(part_id=line.part_id,archived=False).exists()]
    if conflicts:
        sample=', '.join(dict.fromkeys(conflicts[:5]))
        raise ValidationError(f'No se pueden restaurar órdenes que ya tienen un folio activo ({sample}). La versión archivada se conserva en el historial.')
    restored=[{'id':line.pk,'reference':line.reference,'part':line.part.number,'quantity':line.quantity,'captures':Capture.objects.filter(target=line).count()} for line in orders]
    for line in orders:
        line.archived=False
        line.save(update_fields=['archived'])
    program.version+=1
    program.save(update_fields=['version'])
    audit(actor,'restore_demands',program,reason.strip(),orders=restored)
    return {'program':program.pk,'restored':len(restored),'published':program.published}


@transaction.atomic
def inspect(actor,pk):
    require(actor,'plan');lock_ledger()
    return review(Program.objects.select_for_update().get(pk=pk))


@transaction.atomic
def delete(actor,pk,reason,confirmation):
    require(actor,'plan');lock_ledger();check_open(timezone.localdate())
    program=Program.objects.select_for_update().get(pk=pk)
    current=review(program)
    if not current['can_delete']:raise ValidationError(' '.join(current['blocked_reasons']))
    if not confirmation or confirmation!=current['confirmation']:
        raise ValidationError('El programa cambió o no se ha revisado. Vuelve a abrir la confirmación antes de eliminarlo.')
    if not isinstance(reason,str) or not reason.strip():raise ValidationError('Indica el motivo de eliminación.')
    audit(actor,'delete_program',program,reason.strip(),program=current['program'],orders=current['orders'])
    try:
        program.lines.all().delete()
        program.delete()
    except ProtectedError as exc:
        raise ValidationError('El programa tiene registros relacionados y no puede eliminarse.') from exc
    return {'deleted':True,'id':pk,'orders_deleted':current['order_count']}
