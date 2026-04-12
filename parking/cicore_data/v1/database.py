from neo4j import GraphDatabase

class Neo4jDatabase:
    def __init__(self, uri, user, password):
        self.uri = uri
        self.user = user
        self.password = password
        self.driver = None
        self.connect()

    def connect(self):
        try:
            self.driver = GraphDatabase.driver(self.uri, auth=(self.user, self.password))
            self.driver.verify_connectivity()
            print("Successfully connected to Neo4j.")
        except Exception as e:
            print(f"Failed to connect to Neo4j: {e}")
            raise

    def has_existing_data(self):
        try:
            with self.driver.session() as session:
                result = session.run("MATCH (p:Plan) RETURN count(p) as cnt")
                record = result.single()
                return (record and record.get("cnt", 0) > 0)
        except Exception as e:
            print(f"Error checking existing data: {e}")
            return False

    def close(self):
        if self.driver:
            self.driver.close()
