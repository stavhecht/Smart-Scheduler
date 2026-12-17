const awsConfig = {
    Auth: {
        Cognito: {
            userPoolId: 'eu-north-1_5YQH6KTwc',
            userPoolClientId: 'aj399vvlu9inrg8f2p5n4ljam',
            region: 'eu-north-1',
            loginWith: {
                email: true
            }
        }
    }
};

export default awsConfig;
