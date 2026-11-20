from datetime import date
from io import BytesIO
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient
from .diameters import format_diameter, diameter_search_terms
from .models import BalanceGroup, Part, Program, Demand, OpeningBalance, Snapshot
from . import services, surplus


class DiameterFormattingTests(SimpleTestCase):
    def test_exact_catalog_fractions_without_rounding(self):
        cases = {'0.875':'7/8','0.3125':'5/16','0.375':'3/8','0.75':'3/4',
                 '0.625':'5/8','0.5':'1/2','0.25':'1/4','1.125':'1 1/8',
                 '0.015625':'1/64','0.1':'1/10','0.333':'333/1000','2.0':'2',
                 '.875':'7/8','0,875':'7/8'}
        for raw, expected in cases.items():
            with self.subTest(raw=raw): self.assertEqual(format_diameter(raw),expected)

    def test_labels_existing_fractions_and_units_are_preserved(self):
        for value in ['A - 3/8','C - 1/2','SOLDADURA 7/8','7mm','Sin especificar','1 1/8']:
            with self.subTest(value=value): self.assertEqual(format_diameter(value),value)
        self.assertEqual(format_diameter('C - 0.875'),'C - 7/8')
        self.assertEqual(format_diameter('0.5" x 0.25"'),'1/2" x 1/4"')
        self.assertEqual(format_diameter(None),'')
        self.assertEqual(format_diameter(''),'')
        self.assertEqual(format_diameter('PART-A0.875'),'PART-A0.875')

    def test_search_accepts_displayed_fraction_and_catalog_decimal(self):
        self.assertIn('0.875',diameter_search_terms('7/8'))
        self.assertIn('7/8',diameter_search_terms('0.875'))
        self.assertIn('1.125',diameter_search_terms('1 1/8'))
        self.assertEqual(diameter_search_terms('1/0'),['1/0'])


class DiameterPresentationTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_superuser(username='diameter-tests',password=None)
        self.client=APIClient();self.client.force_authenticate(self.user)
        self.part=Part.objects.create(number='DIAM-001',diameter='0.875',customer='LENNOX 1',
                                      universe_id='diameter-test',attributes={'active':True})
        program=Program.objects.create(group=BalanceGroup.objects.create(name='DIAMETROS'),client='LENNOX 1',
            scope='SLP',year=2026,week=46,starts_on=date.fromisocalendar(2026,46,1),
            ends_on=date.fromisocalendar(2026,46,7),reference='DIAM-PROGRAM',published=True)
        self.line=Demand.objects.create(program=program,part=self.part,reference='DIAM-ORDER',
            original=100,quantity=100,attributes_snapshot={'number':self.part.number,'diameter':'0.3125'})

    def assert_sources_unchanged(self):
        self.part.refresh_from_db();self.line.refresh_from_db()
        self.assertEqual(self.part.diameter,'0.875')
        self.assertEqual(self.line.attributes_snapshot['diameter'],'0.3125')
        self.assertEqual(self.line.quantity,100)

    def test_orders_catalog_and_search_show_fractions_without_writing(self):
        result=self.client.get('/api/balance/',{'search':'5/16'})
        self.assertEqual(result.status_code,200)
        self.assertEqual([row['diameter'] for row in result.json()['rows']],['5/16'])
        parts=self.client.get('/api/catalog/').json()['parts']
        self.assertEqual(next(part for part in parts if part['id']==self.part.pk)['diameter'],'7/8')
        self.assert_sources_unchanged()

    def test_order_export_and_historical_snapshot_export_use_fractions(self):
        def exported_diameter(params):
            response=self.client.get('/api/export/',params)
            self.assertEqual(response.status_code,200)
            sheet=load_workbook(BytesIO(response.content),data_only=True).active
            headers=list(next(sheet.values));return sheet.cell(2,headers.index('Diámetro')+1).value
        self.assertEqual(exported_diameter({'order_state':'all'}),'5/16')
        payload=services.balance(self.user,{})
        payload['rows'][0]['diameter']='0.625'
        snapshot=Snapshot.objects.create(date=timezone.localdate(),version=1,payload=payload,
                                         cutoff=timezone.now(),actor=self.user)
        self.assertEqual(exported_diameter({'snapshot':snapshot.pk}),'5/8')
        snapshot.refresh_from_db();self.assertEqual(snapshot.payload['rows'][0]['diameter'],'0.625')
        self.assert_sources_unchanged()

    def test_surplus_from_orders_uses_the_same_fractional_format(self):
        OpeningBalance.objects.create(demand=self.line,credit=5,cutoff=timezone.now())
        result=surplus.inventory(self.user,{})
        self.assertEqual(result['rows'][0]['diameter'],'5/16')
        self.assert_sources_unchanged()
