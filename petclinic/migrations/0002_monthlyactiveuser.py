# Generated for HS_MCP_MONTLY_USER_COUNT metering integration.

import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('petclinic', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='MonthlyActiveUser',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('year_month', models.CharField(db_index=True, max_length=7)),
                ('identity_hash', models.CharField(max_length=64)),
                ('first_seen', models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                'unique_together': {('year_month', 'identity_hash')},
            },
        ),
    ]
