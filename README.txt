This is the root project folder for competitor intelligence - a WIP
    data crawler that crawls to pull data related to plans, deals and devices
    of telecom carriers


setupenv.sh - this is the script to run first once the project has been cloned
    from git.  this is to be executed in a docker Ubuntu-24.04 environment.  
    Other versions of unix may need significant work

    this environment sets up a rootless docker in the ubuntu instance and then
    pulls basic docker images used in the solution

once the environment is setup

execute prunner.sh bbi - this will build the ci/agenticai base docker image 
    which is necessary for all the python code to run and other Dockerfiles
    rely on this image

prunner.sh - read the help of the command.  at a high level one has to run atleast
    2 docker compose orchestrations concurrently using the same project name.
    dbup is a must
    scrapperup will run the crawler and save the results to the db
    appup will run the backend services and frontend app that hosts the UI

    typical runs
    ./prunner.sh dbup abc
    ./prunner.sh appup abc
    ./prunner.sh scrapperup abc

there is also bbix and scrapperxup variations.  bbix will create a base docker image
ci/agenticaixvfb that provides for running the python code within an xvfb setup to 
provide for a virtual screen to run headless=False browsers

scrapperxup is same as scrapperup but uses Dockerfile-xvfb of backend and then runs
within xvfb environment

backend\v1 - the root of all python code for crawler/scrapper, router, and agent
frontend\v1 - the root of the ReactJS application

loader.bat- this is a convenience windows file that can be used to run the scrapper/
crawler.  go through the script and appropriately adjust the environment variables
in the .bat file (need to create a windows environment specific .env file) and the
.env file.  

load_dotenv has been coded to override all the data set at OS level with information
from the .env file thus specified.  

everything goes well, once one has checked out the code the sequence to setup a 
working environment is

setupenv.sh --> establishes a base docker rootless and pulls some docker images
./prunner.sh dbup <project-name> run it and keep it running as this is for the 
    neo4j database
./prunner.sh scrapperxup <project-name> this will run the scrapper and then quit
./prunner.sh appup <project-name> this will start the backend services and frontend
    UI application to be available at http://localhost:3000

Technically multiple projects can be run simultaneously as long as one 
is able to edit the port mappings and let the neo4j database, backednservices and 
frontend all run with unique set of ports

