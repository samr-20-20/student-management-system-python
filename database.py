
import mysql.connector
from mysql.connector import Error
from config import Config


def get_db_connection():
    try:
        connection = mysql.connector.connect(
            **Config.MYSQL_CONFIG
        )

        if connection.is_connected():
            return connection

    except Error:
        return None

    return None
