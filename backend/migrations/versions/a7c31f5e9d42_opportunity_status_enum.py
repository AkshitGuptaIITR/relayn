"""opportunity_status_enum

Turns opportunities.status into a Postgres enum with "applied" as the default, and adds the statuses
no_reply and closed. Existing rows keep the status they have.

Revision ID: a7c31f5e9d42
Revises: 1fd42e59b726
Create Date: 2026-12-29 12:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a7c31f5e9d42'
down_revision: Union[str, Sequence[str], None] = '1fd42e59b726'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

opportunity_status = postgresql.ENUM(
    'lead', 'applied', 'screening', 'assessment', 'interviewing', 'offer',
    'no_reply', 'closed', 'rejected', 'withdrawn',
    name='opportunity_status', create_type=False,
)


def upgrade() -> None:
    """Upgrade schema."""
    opportunity_status.create(op.get_bind(), checkfirst=True)
    # An unknown status stops the migration here and changes nothing
    op.alter_column(
        'opportunities', 'status',
        existing_type=sa.String(length=32), type_=opportunity_status, existing_nullable=False,
        postgresql_using='status::opportunity_status', server_default='applied',
    )
    op.add_column('opportunities', sa.Column('status_before_no_reply', opportunity_status, nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # The older version does not know these two, so give each the closest status it has
    op.execute("UPDATE opportunities SET status = COALESCE(status_before_no_reply, 'applied') WHERE status = 'no_reply'")
    op.execute("UPDATE opportunities SET status = 'withdrawn' WHERE status = 'closed'")
    op.drop_column('opportunities', 'status_before_no_reply')
    op.alter_column('opportunities', 'status', existing_type=opportunity_status, existing_nullable=False, server_default=None)
    op.alter_column(
        'opportunities', 'status',
        existing_type=opportunity_status, type_=sa.String(length=32), existing_nullable=False,
        postgresql_using='status::text',
    )
    op.execute('DROP TYPE opportunity_status')
